#!/usr/bin/env python3
"""
Work-Stealing Multi-Hardware AI Worker Pool with Shared State & Disk Output.
  - Planner (Colab A100, fallback Local GPU) creates contract + N typed tasks.
  - Workers (colab, gpu, npu) pull from own deque or steal from busiest queue,
    read SharedState contract, write outputs to ./pool_output/, and update state.
  - Aggregator (Local NPU, fallback Local GPU) writes pool_output/SUMMARY.md.
"""
import asyncio
import json
import os
import sys
import time
import urllib.request
from collections import deque

WORKERS = {
    "colab": (os.getenv("COLAB_API_URL", "https://your-colab-tunnel.trycloudflare.com/v1/chat/completions"), os.getenv("COLAB_MODEL", "qwen3:32b")),
    "gpu": (os.getenv("GPU_API_URL", "http://127.0.0.1:8088/v1/chat/completions"), os.getenv("GPU_MODEL", "qwen3.5-9b")),
    "npu": ("http://127.0.0.1:13305/api/v1/chat/completions", "qwen3.5-4b-FLM"),
}

OUT_DIR = os.path.join(os.path.dirname(os.path.abspath(__file__)), "pool_output")


def clean_code_output(txt: str) -> str:
    """Strip <think> blocks and markdown code fences from model output."""
    if "</think>" in txt:
        txt = txt.split("</think>", 1)[1]
    txt = txt.strip()
    if txt.startswith("```"):
        lines = txt.splitlines()
        if len(lines) >= 2 and lines[0].startswith("```"):
            lines = lines[1:]
        if lines and lines[-1].strip().startswith("```"):
            lines = lines[:-1]
        txt = "\n".join(lines).strip()
    return txt + ("\n" if txt else "")


def validate_file(fpath: str) -> tuple[bool, str]:
    """Validate generated file on disk; return (ok, error_message)."""
    if not os.path.exists(fpath) or os.path.getsize(fpath) == 0:
        return False, "File is empty (0 bytes)"
    if fpath.endswith(".py"):
        import py_compile
        try:
            py_compile.compile(fpath, doraise=True)
        except Exception as e:
            return False, f"Python syntax error: {e}"
    elif fpath.endswith(".json"):
        try:
            with open(fpath, "r", encoding="utf-8") as f:
                json.load(f)
        except Exception as e:
            return False, f"Invalid JSON: {e}"
    return True, "OK"


def _sync_call(url: str, model: str, prompt: str, max_tokens: int = 1200) -> tuple[int, float, str]:
    body = json.dumps({
        "model": model,
        "messages": [{"role": "user", "content": prompt}],
        "max_tokens": max_tokens,
        "temperature": 0.1,
        "stream": False,
    }).encode("utf-8")
    t0 = time.perf_counter()
    req = urllib.request.Request(url, data=body, headers={"Content-Type": "application/json"})
    with urllib.request.urlopen(req, timeout=120) as resp:
        d = json.loads(resp.read().decode("utf-8"))
    dt = time.perf_counter() - t0
    toks = d.get("usage", {}).get("completion_tokens", 0)
    txt = d.get("choices", [{}])[0].get("message", {}).get("content", "")
    return toks, dt, txt


def save_state(state: dict):
    os.makedirs(OUT_DIR, exist_ok=True)
    with open(os.path.join(OUT_DIR, "shared_state.json"), "w", encoding="utf-8") as f:
        json.dump(state, f, indent=2)


def plan_tasks(goal: str) -> tuple[str, list[dict]]:
    planner_prompt = (
        f"Break this goal into 3-5 independent tasks as JSON: "
        f'{{"contract": "<shared API/port/schema>", "tasks": [{{"target": "colab|gpu|npu", "filename": "<name>", "prompt": "<task>"}}]}}.\n'
        f"Goal: {goal}\nReturn ONLY valid JSON."
    )
    for role in ("colab", "gpu"):
        url, model = WORKERS[role]
        try:
            _, _, raw = _sync_call(url, model, planner_prompt, max_tokens=600)
            s, e = raw.find("{"), raw.rfind("}")
            if s != -1 and e != -1:
                data = json.loads(raw[s : e + 1])
                if data.get("tasks"):
                    print(f"==> Planner ({role.upper()}) created {len(data['tasks'])} tasks.", flush=True)
                    return data.get("contract", goal), data["tasks"]
        except Exception:
            continue
    return goal, [
        {"target": "colab", "filename": "backend.py", "prompt": f"Write Python backend for: {goal}"},
        {"target": "gpu", "filename": "index.html", "prompt": f"Write HTML frontend for: {goal}"},
        {"target": "npu", "filename": "dummy_data.json", "prompt": f"Write JSON dummy data for: {goal}"},
    ]


def pop_or_steal(my_role: str, queues: dict[str, deque]) -> tuple[str | None, dict | None]:
    if queues[my_role]:
        return my_role, queues[my_role].popleft()
    busiest = max((r for r in queues if r != my_role), key=lambda r: len(queues[r]), default=None)
    if busiest and queues[busiest]:
        return busiest, queues[busiest].pop()
    return None, None


async def run_worker(role: str, queues: dict[str, deque], state: dict):
    url, model = WORKERS[role]
    while True:
        origin, task = pop_or_steal(role, queues)
        if task is None:
            break
        tag = f" (STOLEN from {origin.upper()})" if origin != role else ""
        full_prompt = f"/no_think\nShared Contract: {state['contract']}\nReturn ONLY raw file contents (no markdown fences, no prose).\nTask: {task['prompt']}"
        try:
            toks, dt, txt = await asyncio.to_thread(_sync_call, url, model, full_prompt)
            cleaned = clean_code_output(txt)
            fname = os.path.basename(task.get("filename", f"{role}_out.txt"))
            fpath = os.path.join(OUT_DIR, fname)
            with open(fpath, "w", encoding="utf-8") as f:
                f.write(cleaned)
            ok, err = validate_file(fpath)
            retries = task.get("retries", 0)
            if not ok and retries < 2:
                print(f"[{role.upper():5s}{tag}] FAIL ({err}) -> re-queuing fix for {fname}", flush=True)
                queues[role].append({"target": role, "filename": fname, "prompt": f"Fix this error ({err}) and output ONLY valid raw file contents for: {task['prompt']}", "retries": retries + 1})
                continue
            state["completed_files"].append({"file": fname, "worker": role, "origin": origin, "tokens": toks, "sec": round(dt, 2), "valid": ok})
            save_state(state)
            print(f"[{role.upper():5s}{tag}] -> {fname} ({toks} tok in {dt:.1f}s) | valid={ok}", flush=True)
        except Exception as e:
            print(f"[{role.upper():5s}] SKIP ({str(e)[:60]})", flush=True)
            break


def run_aggregator(state: dict):
    files_list = json.dumps(state["completed_files"], indent=2)
    prompt = f"Summarize these generated files into concise Markdown release notes:\n{files_list}"
    for role in ("npu", "gpu"):
        url, model = WORKERS[role]
        try:
            _, _, summary = _sync_call(url, model, prompt, max_tokens=300)
            state["summary"] = summary
            save_state(state)
            with open(os.path.join(OUT_DIR, "SUMMARY.md"), "w", encoding="utf-8") as f:
                f.write(summary)
            print(f"==> Aggregator ({role.upper()}) wrote pool_output/SUMMARY.md", flush=True)
            return
        except Exception:
            continue


async def main():
    goal = " ".join(sys.argv[1:]).strip() or "Build a Python health API + HTML dashboard + dummy KPIs"
    os.makedirs(OUT_DIR, exist_ok=True)
    contract, tasks = await asyncio.to_thread(plan_tasks, goal)
    state = {"goal": goal, "contract": contract, "completed_files": [], "summary": ""}
    save_state(state)

    queues: dict[str, deque] = {k: deque() for k in WORKERS}
    for t in tasks:
        tgt = t.get("target", "gpu")
        queues[tgt if tgt in queues else "gpu"].append(t)

    await asyncio.gather(*(run_worker(r, queues, state) for r in WORKERS))
    await asyncio.to_thread(run_aggregator, state)
    print(f"==> Done! Check {OUT_DIR}/", flush=True)


if __name__ == "__main__":
    asyncio.run(main())
