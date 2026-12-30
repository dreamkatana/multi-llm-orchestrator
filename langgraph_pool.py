#!/usr/bin/env python3
"""Artifact workflow with optional local LangGraph checkpoints and HTTP validation."""
import argparse
import hashlib
import json
import os
from pathlib import Path
from typing import TypedDict
from resilient_pool import atomic, registry
from usage import metered_dispatch
from routing import PREFERENCES

from filelock import FileLock
from langgraph.graph import END, START, StateGraph

try:
    import redis
except ImportError:
    redis = None

OUT_DIR = os.path.join(os.path.dirname(os.path.abspath(__file__)), "pool_output_lg")

class PoolState(TypedDict):
    goal: str
    contract: str
    backend_ok: bool
    frontend_ok: bool
    qa_ok: bool
    retries: int
    errors: list[str]
    summary: str
    missing: list[str]


def persist_state(state: PoolState):
    """Keep local results independent of the optional local Redis mirror."""
    os.makedirs(OUT_DIR, mode=0o700, exist_ok=True)
    atomic(Path(OUT_DIR) / "state.json", json.dumps(state, indent=2))
    if redis is not None and os.getenv("REDIS_STATE_MIRROR") == "1":
        try:
            key = hashlib.sha256(os.fsencode(Path(OUT_DIR).resolve())).hexdigest()[:16]
            with redis.Redis(host="127.0.0.1", port=6379, socket_connect_timeout=1, socket_timeout=1) as r:
                r.set("langgraph:pool:state:" + key, json.dumps(state))
        except Exception:
            pass


def call_llm(role: str, prompt: str, max_tokens: int = 900) -> str:
    results = []
    endpoints = registry()
    if role == "colab" and role not in endpoints:
        role = PREFERENCES["planning"]
    metered_dispatch({"single": (role, prompt, max_tokens)}, endpoints,
             lambda key, output, worker: results.append(output), OUT_DIR)
    return results[0] if results else ""


def planner_node(state: PoolState) -> PoolState:
    state.setdefault("goal", "Build a Python health API + HTML dashboard + dummy KPIs")
    state.setdefault("contract", "")
    state.setdefault("backend_ok", False)
    state.setdefault("frontend_ok", False)
    state.setdefault("qa_ok", False)
    state.setdefault("retries", 0)
    state.setdefault("errors", [])
    state.setdefault("summary", "")
    print("==> [LangGraph: Planner] Defining shared contract...", flush=True)
    goal = state.get("goal") or "Build a Python health API + HTML dashboard + dummy KPIs"
    state["goal"] = goal
    contract = call_llm("colab", f"Define a 3-line technical contract (port 5055, /api/health JSON keys: status, free_ram_gb) for: {goal}", max_tokens=200)
    state["contract"] = contract or "Port 5055, GET /api/health returning {status, free_ram_gb}"
    persist_state(state)
    return state


def workers_node(state: PoolState) -> PoolState:
    os.makedirs(OUT_DIR, exist_ok=True)
    tasks = {}
    endpoints = registry()
    backend = "colab" if "colab" in endpoints else PREFERENCES["code"]
    if not state.get("backend_ok", False):
        err_hint = f"\nPrevious error to fix: {state.get('errors', [])}" if state.get("errors") else ""
        tasks["backend.py"] = (backend, f"Contract: {state.get('contract', '')}{err_hint}\nWrite a minimal Python stdlib http.server on port 5055 serving /api/health. Return ONLY raw Python code.", 1600)
    if not state.get("frontend_ok", False):
        tasks["index.html"] = (PREFERENCES["code"], f"Contract: {state.get('contract', '')}\nWrite a minimal HTML page fetching /api/health and linking styles.css. Return ONLY raw HTML.", 600)
        tasks["styles.css"] = (PREFERENCES["code"], "Write clean minimal CSS for a dark-mode health dashboard with green/red badges. Return ONLY raw CSS.", 300)
    if not state.get("qa_ok", False):
        tasks["dummy_kpis.json"] = (PREFERENCES["data"], 'Return ONLY a valid JSON array of 3 objects with keys "ts" and "latency_ms".', 250)
        tasks["README_QUICK.md"] = (PREFERENCES["documentation"], f"Write 4 concise bullet points documenting how to run: {state.get('goal', '')}", 220)
        tasks["smoke_test.sh"] = (PREFERENCES["code"], "Write a 3-line bash script using curl -sf http://127.0.0.1:5055/api/health. Return ONLY raw bash.", 180)

    root = Path(OUT_DIR)
    progress = root / "artifacts.json"
    durable = (root / "checkpoints.sqlite3").is_file()
    accepted = json.loads(progress.read_text()) if durable and progress.exists() else {}
    def fingerprint(name, output):
        data = (tasks[name], state.get("retries", 0), output)
        return hashlib.sha256(json.dumps(data).encode()).hexdigest()

    def save(name, output, worker):
        atomic(Path(OUT_DIR) / name, output + "\n")
        if durable:
            accepted[name] = fingerprint(name, output + "\n")
            atomic(progress, json.dumps(accepted))

    pending = {name: task for name, task in tasks.items()
               if name not in accepted or not (root / name).is_file()
               or accepted[name] != fingerprint(name, (root / name).read_text(encoding="utf-8"))}
    state["missing"] = metered_dispatch(pending, endpoints, save, OUT_DIR) if pending else []
    persist_state(state)
    return state


def validator_node(state: PoolState) -> PoolState:
    """Static checks only. Generated programs must run in a separate sandbox."""
    errors = []
    groups = {
        "backend_ok": ["backend.py"],
        "frontend_ok": ["index.html", "styles.css"],
        "qa_ok": ["dummy_kpis.json", "README_QUICK.md", "smoke_test.sh"],
    }
    for flag, names in groups.items():
        state[flag] = True
        for name in names:
            try:
                if name in state.get("missing", []):
                    raise ValueError("all workers unavailable")
                content = (Path(OUT_DIR) / name).read_text(encoding="utf-8").strip()
                if not content:
                    raise ValueError("empty artifact")
                if name == "backend.py":
                    compile(content, name, "exec")
                elif name == "dummy_kpis.json":
                    if not isinstance(json.loads(content), list):
                        raise ValueError("expected list")
            except Exception as exc:
                state[flag] = False
                errors.append(f"{name}: {exc}")

    state["errors"] = errors
    if errors:
        state["retries"] += 1
        print(f"==> [LangGraph: Validator] FAIL (retry {state['retries']}/2): {errors}", flush=True)
    else:
        print("==> [LangGraph: Validator] Static checks passed", flush=True)
    persist_state(state)
    return state


def clarify_node(state: PoolState) -> PoolState:
    helper = PREFERENCES["planning"]
    print("==> [LangGraph: Clarify] Resolving errors/doubts...", flush=True)
    advice = call_llm(
        helper,
        f"Contract: {state.get('contract', '')}\nErrors/Doubts: {state.get('errors', [])}\n"
        "Give a 2-line technical fix instruction so the worker succeeds.",
        max_tokens=180,
    )
    if advice:
        state["contract"] = f"{state.get('contract', '')}\nClarification: {advice}"
    persist_state(state)
    return state


def route_after_validation(state: PoolState) -> str:
    if state["errors"] and state["retries"] < 2:
        return "clarify"
    return "aggregator"


def aggregator_node(state: PoolState) -> PoolState:
    state["summary"] = f"Static checks: backend={state['backend_ok']}, frontend={state['frontend_ok']}, qa={state['qa_ok']}"
    persist_state(state)
    print(f"==> [LangGraph: Aggregator] {state['summary']}", flush=True)
    return state


def build_graph(checkpointer=None, *, interrupt_after=None):
    g = StateGraph(PoolState)
    g.add_node("planner", planner_node)
    g.add_node("workers", workers_node)
    g.add_node("validator", validator_node)
    g.add_node("clarify", clarify_node)
    g.add_node("aggregator", aggregator_node)
    g.add_edge(START, "planner")
    g.add_edge("planner", "workers")
    g.add_edge("workers", "validator")
    g.add_conditional_edges("validator", route_after_validation, {"clarify": "clarify", "aggregator": "aggregator"})
    g.add_edge("clarify", "workers")
    g.add_edge("aggregator", END)
    return g.compile(checkpointer=checkpointer, interrupt_after=interrupt_after)


def persistent_run(folder, goal, resume=False, *, interrupt_after=None):
    """One graph per private directory. Only resume a trusted local checkpoint."""
    from langgraph.checkpoint.sqlite import SqliteSaver

    global OUT_DIR
    old_dir = OUT_DIR
    database = folder / "checkpoints.sqlite3"
    if resume:
        if goal or not database.is_file():
            raise ValueError("Resume requires an existing checkpoint and no new goal")
    else:
        folder.mkdir(parents=True, mode=0o700, exist_ok=False)
    config = {"configurable": {"thread_id": "artifacts"}}
    with FileLock(folder / "graph.lock", timeout=0), SqliteSaver.from_conn_string(str(database)) as ck:
        OUT_DIR = str(folder)
        try:
            app = build_graph(ck, interrupt_after=interrupt_after)
            if resume:
                snapshot = app.get_state(config)
                if not snapshot.values:
                    raise ValueError("No previous workflow state")
                if not snapshot.next:
                    return snapshot.values
            return app.invoke(None if resume else {"goal": goal}, config)
        finally:
            OUT_DIR = old_dir


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("goal", nargs="*")
    parser.add_argument("--run-dir", type=Path)
    parser.add_argument("--resume", action="store_true")
    parser.add_argument("--functional", action="store_true")
    args = parser.parse_args()
    goal = " ".join(args.goal).strip()
    if args.resume and (not args.run_dir or goal):
        parser.error("Use --resume with --run-dir and no new goal")
    if args.run_dir:
        try:
            result = persistent_run(args.run_dir, goal, args.resume)
        except ImportError:
            parser.error("Install the optional LangGraph SQLite checkpointer")
    else:
        result = build_graph().invoke({"goal": goal})
    print(result["summary"])
    if result["errors"]:
        return 2
    if args.functional:
        from functional import check
        folder = args.run_dir or Path(OUT_DIR)
        status = check(folder / "backend.py")
        atomic(folder / "functional.json", json.dumps({"http": status}))
        print("Isolated HTTP check:", status)
        return 0 if status == "passed" else 2
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
