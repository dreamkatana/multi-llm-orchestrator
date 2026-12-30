# Linux inference benchmark

Historical alpha reference `71d29aac`. The inputs and reference answers remain immutable. See [the measured report](../../docs/validation.md) for results and [the operating plan](../../PLAN.md) for current priorities.

## 1. Reference points

The initial design reviewed GPU Router for idempotent submission and accounting, SOLLOL for device eligibility and LiteLLM for transport and retry classification. Adapt individual mechanisms and retain one owner for retries. Record the source revision if reusing code.

## 2. Linux environment

Start only the devices being compared. Record the kernel, driver, runtime, model, quantization, context, RAM, zram, memory pressure and available accelerators. Integrated GPU memory shares system RAM. Keep model warm-up separate from measured requests.

## 3. Measurement policy

Measure approved work. Keep live quotas and costs manual in the current version. Never infer billing, renewal policies or hardware allocation from the requested configuration. Use the same tasks and limits across comparable runs.

## 4. Local alpha reproduction

From the repository root, activate the virtual environment and use a separate reference worktree if code differs from the reference. The following commands assume the reference AMD endpoints. Save all raw outputs privately under `.runs/`. Begin with q3 and check the recorded devices as well as the answers.

```bash
git rev-parse HEAD
git status --short
python -V
python -m unittest -v
export KIT="$PWD/benchmarks/v2"
export OUT="$PWD/.runs/benchmark/$(git rev-parse --short HEAD)-$(date +%Y%m%d-%H%M%S)"
mkdir -p "$OUT"
export GPU_API_URL=http://127.0.0.1:8088/v1/chat/completions
export NPU_API_URL=http://127.0.0.1:13305/api/v1/chat/completions
export GPU_MODEL=qwen3.5-9b NPU_MODEL=qwen3.5-4b-FLM
export GPU_API_KEY='' NPU_API_KEY='' COLAB_API_URL=''
export WORKERS=gpu,npu
python batch.py "$OUT/check" --tasks "$KIT/q3.json"
python batch.py "$OUT/check" --status
```

### Repeatable timing

The full matrix is 45 foreground batches and 1,080 tasks before retries. Use one repetition of q12 per mode for an initial check. Use a new output directory for each campaign. Warm each available device beforehand and stop if persistent memory pressure makes results unreliable.

```bash
modes=(gpu npu gpu,npu)
for suite in q12 q30 q30-320
do
  for rep in 1 2 3 4 5
  do
    for pos in 0 1 2
    do
      mode=${modes[$(((rep + pos - 1) % 3))]}
      run="$OUT/$suite-$mode-$rep"
      WORKERS="$mode" /usr/bin/time -f '%e' -o "$run.seconds" \
        python -u batch.py "$run" --tasks "$KIT/$suite.json" \
        > "$run.log" 2>&1
      echo "$?" > "$run.exit"
    done
  done
done
```

### Correctness

Score parsed values against the reference answers. Canonical serialization allows different key ordering while distinguishing booleans, integers and strings. This check reads JSON without executing the answers. Compare both q30 token limits. The third command block emits one summary row per timed run.

```bash
python - "$KIT" "$OUT" <<'PY'
import csv, json, pathlib, sys
kit, out = map(pathlib.Path, sys.argv[1:])
def read(path):
    return json.loads(path.read_text(encoding="utf-8"))
def canonical(value):
    return json.dumps(value, sort_keys=True, ensure_ascii=False)
gold = read(kit / "gabarito.json")
with (out / "summary.csv").open("w", newline="") as stream:
    writer = csv.writer(stream)
    writer.writerow(["run","exit","submitted","received","correct","pending","extra","seconds","correct_per_minute"])
    for timing in sorted(out.glob("*.seconds")):
        folder = timing.with_suffix("")
        suite = folder.name.split("-")[0]
        ids = {x["id"] for x in read(kit / (suite + ".json"))}
        path = folder / "results.json"
        results = read(path) if path.exists() else {}
        received = ids.intersection(results)
        correct = 0
        for key in received:
            try:
                value = json.loads(results[key]["answer"])
                correct += canonical(value) == canonical(gold[key])
            except (KeyError, TypeError, ValueError):
                pass
        seconds = float(timing.read_text().splitlines()[-1])
        code = timing.with_suffix(".exit").read_text().strip()
        writer.writerow([folder.name,code,len(ids),len(received),correct,
                         len(ids-received),len(results.keys()-ids),seconds,
                         round(60*correct/seconds,3) if seconds else ""])
PY
```

### Background execution and resume

The launcher returns after dispatching the process. Inspect progress and the private worker log. If a batch stops with missing tasks, rerun it without `--tasks` and verify that committed answers are unchanged.

```bash
WORKERS=gpu,npu python batch.py "$OUT/bg" --tasks "$KIT/q12.json" --background
python batch.py "$OUT/bg" --status
tail -n 15 "$OUT/bg/worker.log"
```

## 5. Incremental comparisons

Change one factor at a time. Compare single GPU and NPU, combined local, then one remote provider. Measure setup, queue wait, inference, collection and release separately. In programming tasks, freeze the inputs, expected outputs and rubric before running. Execute generated code only with isolation. Compare time to accepted output, not raw throughput alone.

## 6. Failure cases

| Injected condition | Expected outcome |
|---|---|
| Worker disconnects or times out | A healthy worker takes unresolved tasks |
| All endpoints fail | Attempts stop and pending IDs are reported |
| Deterministic bad request | Other tasks remain eligible |
| Ambiguous cloud submission | Reconcile the original job identity |
| Partial or unexpected receipt | Preserve accepted results and reject unknown IDs |
| Memory pressure | Pause eligible background work without inducing hardware OOM |

Use correct unique tasks per elapsed minute as the main productivity measure. Report submitted, received, accepted, pending and retries separately. Measure p95 only with enough independent latency observations. Use `simulacao.csv` for the recorded pre-implementation simulation. It measures the scheduler with artificial 5 ms and 10 ms endpoints and cannot predict hardware performance.

## 7. Evidence

See [the report](../../docs/validation.md) and `local_summary.csv`, `legacy_summary.csv`, `cloud_summary.csv`, `fleet_summary.csv`. The original v1 benchmark can overwrite historical outputs. Run it in a separate worktree when reproducing v1.
