"""Publish only reviewed synthetic benchmark aggregates and a fresh CPU probe."""
import csv
import json
import os
import statistics
import time
from html import escape
from pathlib import Path

from routing import preference

KIT = Path("benchmarks/v2")


def probe():
    prompts = [t["prompt"] for t in json.loads((KIT / "q30.json").read_text())]
    roles = [preference(p) for p in prompts]
    if roles.count("gpu") != 10 or roles.count("npu") != 20:
        raise ValueError("Check routing on the fixed q30 probe")
    samples = []
    for _ in range(101):
        start = time.process_time_ns()
        for prompt in prompts:
            preference(prompt)
        samples.append((time.process_time_ns() - start) / 1e6)
    return statistics.median(samples)


def rows(name):
    with (KIT / name).open() as f:
        return list(csv.DictReader(f))


def table(headers, data):
    def row(values, tag):
        return "<tr>" + "".join(f"<{tag}>{escape(str(v))}</{tag}>" for v in values) + "</tr>"
    return "<table>" + row(headers, "th") + "".join(row(r, "td") for r in data) + "</table>"


def build():
    ms = probe()
    local = rows("local_summary.csv")
    ab = rows("legacy_summary.csv")
    total = sum(int(r["gpu"]) + int(r["npu"]) for r in local)
    correct = sum(int(r["correct"]) for r in local)
    runs = sum(int(r["runs"]) for r in ab)
    if (total, correct, runs) != (1080, 1019, 38):
        raise ValueError("Review updated benchmark totals before publication")
    summary = f"""## Routing and inference metrics

**CPU routing** · {ms:.3f} ms per 30 prompts, median of 101 passes. 10 GPU preferences and 20 NPU preferences. No model calls.

**Local NPU sample** · 119 input + 51 output tokens on 3 synthetic requests, zero API fees at configured local rates.

**AMD hardware archive** · 1,019 / 1,080 exact JSON matches. 38 separate legacy workload batches. No billing data was collected in these archived runs.
"""
    if "GITHUB_STEP_SUMMARY" in os.environ:
        with open(os.environ["GITHUB_STEP_SUMMARY"], "a") as f:
            f.write(summary)
    print(summary)
    json_table = table(["Suite", "Worker", "Runs", "Median s", "Correct", "Correct/min"],
        [(r["suite"], r["workers"], r["runs"], r["median_s"],
          f'{r["correct"]}/{int(r["gpu"])+int(r["npu"])}', r["median_correct_min"]) for r in local])
    ab_table = table(["Tasks", "Worker", "Version", "Runs", "Median s", "Tokens/s", "At limit"],
        [(r["tasks"], r["mode"], r["version"], r["runs"], r["median_seconds"],
          r["median_tps"], r["truncated"]) for r in ab])
    page = f"""<!doctype html><html lang="en"><meta charset="utf-8">
<meta name="viewport" content="width=device-width, initial-scale=1">
<title>Local inference | Routing metrics</title>
<style>
body{{margin:4vw auto;padding:0 5%;max-width:980px;background:#0b1524;color:#edf4fc;font:16px/1.5 system-ui}}
b,small{{color:#6be0c3}}h1{{font-size:clamp(2rem,5vw,4rem);line-height:1.05}}
h2{{margin:2rem 0 .4rem}}p{{color:#b4c6dc;max-width:76ch}}
article{{border-left:4px solid #6be0c3;background:#15273d;padding:1.3rem}}
section{{overflow:auto}}table{{width:100%;border-collapse:collapse;font-variant-numeric:tabular-nums}}
th,td{{padding:.65rem;text-align:right;white-space:nowrap;border-bottom:1px solid #293d54}}
th:first-child,td:first-child{{text-align:left}}th{{color:#9bc5ff}}tr:hover{{background:#193149}}
</style><main><small>MULTI-LLM ORCHESTRATOR / V2</small><h1>Local inference metrics</h1>
<article><b>{ms:.3f} ms</b> per 30 prompts · CPU routing only
<p>Median of 101 passes on this runner. Worker hints removed. 10 GPU and 20 NPU preferences. No inference calls.</p></article>
<h2>Token accounting · 30 Dec 2026</h2>
<p>Local NPU · Qwen3.5 4B · q3 · 3 completed attempts · 119 input and 51 output tokens · 3.61 s. Configured API fees were $0. Electricity and avoided spend were not measured.</p>
<h2>AMD archive · 29 Dec 2026</h2>
<p>Radeon 860M and XDNA 2 · Qwen3.5 9B and 4B · revision 5a4850f.
The following measurements predate automatic routing and cost tracking. Billing and savings are unknown.</p>
<h2>JSON accuracy · {correct:,} / {total:,}</h2>
<p>45 warm batches. Exact answers with type checks. All requests completed.</p><section>{json_table}</section>
<h2>Original workload · {runs} batches</h2>
<p>160-token cap. Structural checks only. The partial campaign ended before the 320-token comparison. Output lengths vary.</p>
<section>{ab_table}</section></main></html>"""
    folder = Path("build")
    folder.mkdir(exist_ok=True)
    (folder / "metrics.html").write_text(page, encoding="utf-8")


if __name__ == "__main__":
    build()
