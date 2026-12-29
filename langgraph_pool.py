#!/usr/bin/env python3
"""
LangGraph + Redis Multi-Hardware Orchestrator (Colab A100 + Local GPU + Local NPU).
Implements a stateful, self-healing graph:
  planner -> workers (backend, frontend, qa) -> validator -> [fix loop or aggregator]
Persists Shared State to Redis (127.0.0.1:6379) when available, with JSON fallback.
"""
import json
import os
import py_compile
import random
import subprocess
import sys
import threading
import time
import urllib.request
from collections import deque
from concurrent.futures import ThreadPoolExecutor
from typing import TypedDict

from langgraph.graph import END, START, StateGraph

try:
    import redis
except ImportError:
    redis = None

OUT_DIR = os.path.join(os.path.dirname(os.path.abspath(__file__)), "pool_output_lg")

ENDPOINTS = {
    "colab": (os.getenv("COLAB_API_URL", "https://your-colab-tunnel.trycloudflare.com/v1/chat/completions"), os.getenv("COLAB_MODEL", "qwen3:14b")),
    "gpu": (os.getenv("GPU_API_URL", "http://127.0.0.1:8088/v1/chat/completions"), os.getenv("GPU_MODEL", "qwen3.5-9b")),
    "npu": ("http://127.0.0.1:13305/api/v1/chat/completions", "qwen3.5-4b-FLM"),
}


class PoolState(TypedDict):
    goal: str
    contract: str
    backend_ok: bool
    frontend_ok: bool
    qa_ok: bool
    retries: int
    errors: list[str]
    summary: str


def persist_state(state: PoolState):
    """Save state to Redis (if active) and local JSON mirror."""
    os.makedirs(OUT_DIR, exist_ok=True)
    with open(os.path.join(OUT_DIR, "state.json"), "w", encoding="utf-8") as f:
        json.dump(state, f, indent=2)
    if redis is not None:
        try:
            r = redis.Redis(host="127.0.0.1", port=6379, socket_connect_timeout=1)
            r.set("langgraph:pool:state", json.dumps(state))
        except Exception:
            pass


def call_llm(role: str, prompt: str, max_tokens: int = 900) -> str:
    """Call target hardware endpoint; falls back to next available if offline."""
    order = [role] + [r for r in ("gpu", "npu") if r != role]
    for r in order:
        url, model = ENDPOINTS[r]
        body = json.dumps({
            "model": model,
            "messages": [{"role": "user", "content": f"/no_think\n{prompt}"}],
            "max_tokens": max_tokens,
            "temperature": 0.1,
            "stream": False,
        }).encode("utf-8")
        try:
            req = urllib.request.Request(url, data=body, headers={"Content-Type": "application/json"})
            with urllib.request.urlopen(req, timeout=90) as resp:
                d = json.loads(resp.read().decode("utf-8"))
            msg = d.get("choices", [{}])[0].get("message", {})
            txt = msg.get("content") or ""
            if "</think>" in txt:
                txt = txt.split("</think>", 1)[1]
            txt = txt.strip()
            if txt.startswith("```"):
                lines = txt.splitlines()[1:]
                if lines and lines[-1].strip().startswith("```"):
                    lines = lines[:-1]
                txt = "\n".join(lines).strip()
            if txt:
                return txt
        except Exception:
            continue
    return ""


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
    queues = {
        "colab": deque(),
        "gpu": deque(),
        "npu": deque(),
    }
    if not state.get("backend_ok", False):
        err_hint = f"\nPrevious error to fix: {state.get('errors', [])}" if state.get("errors") else ""
        queues["colab"].append(("backend.py", f"Contract: {state.get('contract', '')}{err_hint}\nWrite a minimal Python stdlib http.server on port 5055 serving /api/health. Return ONLY raw Python code.", 1600))
    if not state.get("frontend_ok", False):
        queues["gpu"].append(("index.html", f"Contract: {state.get('contract', '')}\nWrite a minimal HTML page fetching /api/health and linking styles.css. Return ONLY raw HTML.", 600))
        queues["gpu"].append(("styles.css", "Write clean minimal CSS for a dark-mode health dashboard with green/red badges. Return ONLY raw CSS.", 300))
    if not state.get("qa_ok", False):
        queues["npu"].append(("dummy_kpis.json", 'Return ONLY a valid JSON array of 3 objects with keys "ts" and "latency_ms".', 250))
        queues["npu"].append(("README_QUICK.md", f"Write 4 concise bullet points documenting how to run: {state.get('goal', '')}", 220))
        queues["npu"].append(("smoke_test.sh", "Write a 3-line bash script using curl -sf http://127.0.0.1:5055/api/health. Return ONLY raw bash.", 180))

    lock = threading.Lock()

    def pop_or_steal(role: str):
        with lock:
            if queues[role]:
                return role, queues[role].popleft()
            busiest = max((r for r in queues if r != role), key=lambda r: len(queues[r]), default=None)
            if busiest and queues[busiest]:
                return busiest, queues[busiest].pop()
            return None, None

    def worker_loop(role: str):
        while True:
            origin, item = pop_or_steal(role)
            if item is None:
                break
            fname, prompt, max_toks = item
            tag = f" (STOLEN from {origin.upper()})" if origin != role else ""
            print(f"==> [LangGraph: {role.upper()}{tag}] Writing {fname}...", flush=True)
            out = call_llm(role, prompt, max_tokens=max_toks)
            with open(os.path.join(OUT_DIR, fname), "w", encoding="utf-8") as f:
                f.write(out + "\n")

    with ThreadPoolExecutor(max_workers=3) as pool:
        for j in [pool.submit(worker_loop, r) for r in ("colab", "gpu", "npu")]:
            j.result()

    persist_state(state)
    return state


def validator_node(state: PoolState) -> PoolState:
    errors = []
    b_path = os.path.join(OUT_DIR, "backend.py")
    f_path = os.path.join(OUT_DIR, "index.html")
    q_path = os.path.join(OUT_DIR, "dummy_kpis.json")

    try:
        assert os.path.getsize(b_path) > 20
        py_compile.compile(b_path, doraise=True)
        proc = subprocess.Popen([sys.executable, b_path], cwd=OUT_DIR, stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL)
        try:
            time.sleep(1.5)
            with urllib.request.urlopen("http://127.0.0.1:5055/api/health", timeout=3) as resp:
                assert resp.status == 200
        finally:
            proc.terminate()
            proc.wait(timeout=3)
        state["backend_ok"] = True
    except Exception as e:
        state["backend_ok"] = False
        errors.append(f"backend.py: {e}")

    try:
        assert os.path.getsize(f_path) > 20
        state["frontend_ok"] = True
    except Exception as e:
        state["frontend_ok"] = False
        errors.append(f"index.html: {e}")

    try:
        with open(q_path, "r", encoding="utf-8") as f:
            json.load(f)
        state["qa_ok"] = True
    except Exception as e:
        state["qa_ok"] = False
        errors.append(f"dummy_kpis.json: {e}")

    state["errors"] = errors
    if errors:
        state["retries"] += 1
        print(f"==> [LangGraph: Validator] FAIL (retry {state['retries']}/2): {errors}", flush=True)
    else:
        print("==> [LangGraph: Validator] ALL PASSED!", flush=True)
    persist_state(state)
    return state


def clarify_node(state: PoolState) -> PoolState:
    """Pick a random available LLM (colab, gpu, npu) to resolve errors/doubts before retrying."""
    helper = random.choice(["colab", "gpu", "npu"])
    print(f"==> [LangGraph: Clarify ({helper.upper()})] Resolving errors/doubts...", flush=True)
    advice = call_llm(
        helper,
        f"Contract: {state.get('contract', '')}\nErrors/Doubts: {state.get('errors', [])}\n"
        "Give a 2-line technical fix instruction so the worker succeeds.",
        max_tokens=180,
    )
    if advice:
        state["contract"] = f"{state.get('contract', '')}\nClarification ({helper}): {advice}"
    persist_state(state)
    return state


def route_after_validation(state: PoolState) -> str:
    if state["errors"] and state["retries"] < 2:
        return "clarify"
    return "aggregator"


def aggregator_node(state: PoolState) -> PoolState:
    state["summary"] = f"Completed: backend={state['backend_ok']}, frontend={state['frontend_ok']}, qa={state['qa_ok']}"
    persist_state(state)
    print(f"==> [LangGraph: Aggregator] {state['summary']}", flush=True)
    return state


def build_graph():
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
    return g.compile()


if __name__ == "__main__":
    goal = " ".join(sys.argv[1:]).strip() or "Build a Python health API + HTML dashboard + dummy KPIs"
    app = build_graph()
    init_state: PoolState = {
        "goal": goal,
        "contract": "",
        "backend_ok": False,
        "frontend_ok": False,
        "qa_ok": False,
        "retries": 0,
        "errors": [],
        "summary": "",
    }
    app.invoke(init_state)
