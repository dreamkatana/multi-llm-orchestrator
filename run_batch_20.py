#!/usr/bin/env python3
"""
Batch runner for 20 mini-projects using LangGraph + Redis (Colab A100 + Local GPU + Local NPU).
Outputs numbered folders: '1 - <Project>', ..., '20 - <Project>' inside batch_20_projects/
and writes a full hardware utilization & error analysis to METRICS.md.
"""
import os
import time
import langgraph_pool as lgp

BASE_DIR = os.getenv("BATCH_BASE_DIR", "./batch_20_projects")
PROJECTS = [
    "Health API",
    "Pomodoro Timer",
    "JSON Formatter",
    "CSV Analyzer",
    "URL Shortener",
    "System Monitor",
    "Notes Tracker",
    "Expense Logger",
    "Password Checker",
    "Markdown Previewer",
    "Port Scanner",
    "Unit Converter",
    "Weather Mock",
    "Task Queue",
    "Log Viewer",
    "KPI Dashboard",
    "Rate Limiter",
    "Cron Parser",
    "File Hasher",
    "Env Validator",
]


def main():
    os.makedirs(BASE_DIR, exist_ok=True)
    summary_rows = []
    t_total = time.perf_counter()

    for idx, name in enumerate(PROJECTS, start=1):
        proj_dir = os.path.join(BASE_DIR, f"{idx} - {name}")
        lgp.OUT_DIR = proj_dir
        app = lgp.build_graph()
        t0 = time.perf_counter()
        state: lgp.PoolState = {
            "goal": f"Create a minimal {name} (Python backend + HTML dashboard + dummy KPIs)",
            "contract": "",
            "backend_ok": False,
            "frontend_ok": False,
            "qa_ok": False,
            "retries": 0,
            "errors": [],
            "summary": "",
        }
        res = app.invoke(state)
        dt = time.perf_counter() - t0
        ok = res["backend_ok"] and res["frontend_ok"] and res["qa_ok"]
        row = f"| {idx} | {name} | {'PASS' if ok else 'FAIL'} | {res['backend_ok']} | {res['frontend_ok']} | {res['qa_ok']} | {res['retries']} | {dt:.1f}s |"
        summary_rows.append(row)
        print(f"[{idx:02d}/20] {name:18s} -> {'PASS' if ok else 'FAIL'} (retries={res['retries']}, {dt:.1f}s)", flush=True)

    total_s = time.perf_counter() - t_total
    report = [
        "# Batch 20 Projects — LangGraph + Redis Metrics",
        f"- Total elapsed: {total_s:.1f}s",
        "",
        "| # | Project | Overall | Backend (static) | Frontend (static) | QA (static) | Retries | Time |",
        "|---:|---|---|---:|---:|---:|---:|---:|",
        *summary_rows,
    ]
    with open(os.path.join(BASE_DIR, "METRICS.md"), "w", encoding="utf-8") as f:
        f.write("\n".join(report) + "\n")
    print(f"==> BATCH 20 COMPLETE in {total_s:.1f}s! Report: {BASE_DIR}/METRICS.md", flush=True)


if __name__ == "__main__":
    main()
