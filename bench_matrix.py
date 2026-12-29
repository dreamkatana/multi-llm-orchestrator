#!/usr/bin/env python3
"""
Multi-Hardware Benchmark Matrix for GitHub Pages:
Compares Sequential, Partial Parallel (GPU+NPU), Full Parallel (No Work-Stealing),
and Full Parallel + Work-Stealing across dozens of tasks and parameter variations.
Saves exact measured metrics to docs/benchmark_results.json.
"""
import asyncio
import json
import os
import threading
import time
import urllib.request
from collections import deque

DOCS_DIR = os.path.join(os.path.dirname(os.path.abspath(__file__)), "docs")
OUT_JSON = os.path.join(DOCS_DIR, "benchmark_results.json")

ENDPOINTS = {
    "colab": (os.getenv("COLAB_API_URL", "https://your-colab-tunnel.trycloudflare.com/v1/chat/completions"), os.getenv("COLAB_MODEL", "qwen3:14b")),
    "gpu": (os.getenv("GPU_API_URL", "http://127.0.0.1:8088/v1/chat/completions"), os.getenv("GPU_MODEL", "qwen3.5-9b")),
    "npu": ("http://127.0.0.1:13305/api/v1/chat/completions", "qwen3.5-4b-FLM"),
}


def check_live_endpoints() -> dict:
    live = {}
    for role, (url, model) in ENDPOINTS.items():
        try:
            body = json.dumps({
                "model": model,
                "messages": [{"role": "user", "content": "/no_think Say OK"}],
                "max_tokens": 5,
                "stream": False,
            }).encode("utf-8")
            req = urllib.request.Request(url, data=body, headers={"Content-Type": "application/json"})
            with urllib.request.urlopen(req, timeout=15) as r:
                if r.status == 200:
                    live[role] = (url, model)
        except Exception as e:
            print(f"[SKIP] {role} offline: {e}", flush=True)
    return live


def call_one(url: str, model: str, prompt: str, max_tokens: int) -> tuple[int, float]:
    body = json.dumps({
        "model": model,
        "messages": [{"role": "user", "content": f"/no_think\n{prompt}"}],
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
    return toks, dt


def make_tasks(n: int) -> list[tuple[str, str]]:
    templates = [
        ("colab", "Write a 5-line Python health check function returning JSON status."),
        ("gpu", "Write a 5-line HTML/CSS status badge component."),
        ("npu", "Generate 2 JSON latency KPI records with timestamp and ms."),
    ]
    return [templates[i % 3] for i in range(n)]


async def run_mode(name: str, tasks: list[tuple[str, str]], active_roles: list[str], work_stealing: bool, max_tokens: int, live: dict) -> dict:
    queues = {r: deque() for r in active_roles}
    for idx, (tgt, prompt) in enumerate(tasks):
        assigned = tgt if tgt in queues else active_roles[idx % len(active_roles)]
        queues[assigned].append((assigned, prompt))

    lock = threading.Lock()
    stats = {"tokens": 0, "stolen": 0, "by_worker": {r: {"tasks": 0, "tokens": 0} for r in active_roles}}

    def pop_task(role: str):
        with lock:
            if queues[role]:
                return queues[role].popleft()
            if work_stealing:
                busiest = max((r for r in active_roles if r != role), key=lambda r: len(queues[r]), default=None)
                if busiest and queues[busiest]:
                    stats["stolen"] += 1
                    return queues[busiest].pop()
            return None

    async def worker(role: str):
        url, model = live[role]
        while True:
            item = pop_task(role)
            if item is None:
                break
            _, prompt = item
            try:
                toks, _ = await asyncio.to_thread(call_one, url, model, prompt, max_tokens)
                with lock:
                    stats["tokens"] += toks
                    stats["by_worker"][role]["tasks"] += 1
                    stats["by_worker"][role]["tokens"] += toks
            except Exception as e:
                print(f"  [{name}:{role}] err: {str(e)[:60]}", flush=True)
                break

    t0 = time.perf_counter()
    await asyncio.gather(*(worker(r) for r in active_roles))
    wall = time.perf_counter() - t0
    tps = stats["tokens"] / max(wall, 0.01)
    rec = {
        "mode": name,
        "num_tasks": len(tasks),
        "max_tokens": max_tokens,
        "work_stealing": work_stealing,
        "wall_s": round(wall, 2),
        "total_tokens": stats["tokens"],
        "agg_tok_s": round(tps, 2),
        "stolen_tasks": stats["stolen"],
        "by_worker": stats["by_worker"],
    }
    print(f"==> [{name}] {len(tasks)} tasks (max_tok={max_tokens}) -> {wall:.1f}s | {stats['tokens']} tok ({tps:.1f} tok/s) | stolen={stats['stolen']}", flush=True)
    return rec


async def main():
    os.makedirs(DOCS_DIR, exist_ok=True)
    live = check_live_endpoints()
    print("Live endpoints:", list(live.keys()), flush=True)
    all_roles = [r for r in ("colab", "gpu", "npu") if r in live]
    local_roles = [r for r in ("gpu", "npu") if r in live]

    results = []
    # 12-task comparison across 4 architectures
    t12 = make_tasks(12)
    if "gpu" in live:
        results.append(await run_mode("Sequential (1 Worker: GPU)", t12, ["gpu"], False, 160, live))
    if len(local_roles) >= 2:
        results.append(await run_mode("Partial Parallel (GPU+NPU)", t12, local_roles, False, 160, live))
    if len(all_roles) >= 2:
        results.append(await run_mode("Full Parallel (No Stealing)", t12, all_roles, False, 160, live))
        results.append(await run_mode("Full Parallel + Work-Stealing", t12, all_roles, True, 160, live))

    # 30-task stress + parameter sweep (max_tokens=160 vs 320)
    t30 = make_tasks(30)
    if len(all_roles) >= 2:
        results.append(await run_mode("30 Tasks (No Stealing, tok=160)", t30, all_roles, False, 160, live))
        results.append(await run_mode("30 Tasks (Work-Stealing, tok=160)", t30, all_roles, True, 160, live))
        results.append(await run_mode("30 Tasks (Work-Stealing, tok=320)", t30, all_roles, True, 320, live))

    with open(OUT_JSON, "w", encoding="utf-8") as f:
        json.dump({"live_endpoints": list(live.keys()), "results": results}, f, indent=2)
    print(f"==> SAVED {OUT_JSON}", flush=True)


if __name__ == "__main__":
    asyncio.run(main())
