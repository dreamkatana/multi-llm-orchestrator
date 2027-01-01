# Finite cloud jobs

Use Python 3.11+ from the repository root. Local batch, SQLite and IDE modes require no cloud credentials. No tests invoke live vendor CLIs. Keep each job in its own ignored directory under `.runs/`. The generated Python file contains the prompts; keep credentials and secrets out of task text. CLI history may retain script contents.

## Setup and quota checks

Install the [official Colab CLI](https://github.com/googlecolab/google-colab-cli) separately on Linux or macOS. Install the [Kaggle CLI](https://github.com/Kaggle/kaggle-cli) in a separate environment. Optional dependencies are listed in `requirements-optional.txt`. The client looks next to the active Python executable and on PATH. Use `COLAB_CLI` or `KAGGLE_CLI` to point to a specific executable. Authenticate interactively with the vendor outside the controller. Never paste tokens into a task, a Git file or an issue.

```sh
python cloud.py quota colab
python cloud.py quota kaggle
python cloud.py quota benchmarks
```

Quota readings are live. GPU hours, compute units and benchmark credits are separate. Missing quota, insufficient capacity or unknown formats prevent a new submission. For Colab, use an eligible paid account with a positive balance, review the [managed runtime rules](https://research.google.com/colaboratory/faq.html) and leave other sessions untouched. For Kaggle, review the [acceptable use policy](https://www.kaggle.com/aup) and confirm access to private GPU notebooks and Internet before testing.

## Local limits and reconciliation

The controller reserves the requested maximum in a shared SQLite ledger under `.runs/limits/` before invoking the provider. Simultaneous controllers in this checkout cannot spend the same reserved balance. Only one managed Colab reservation can be active. A Kaggle reservation includes 36 seconds of rounding allowance. A lost submission reply leaves the reservation active until reconciliation. Do not delete the ledger to retry a submission.

Export the optional per-provider daily and monthly limits shown in `.env.example` in the controller shell. The cloud commands never source your project secrets file. The counters use the UTC start day and month. Each finished job counts for the full reservation unless you enter a confirmed amount. Actual charges can differ from these estimates. External activity, other checkouts and delayed balance updates remain outside this ledger.

```sh
python quota_ledger.py
python quota_ledger.py settle JOB_REFERENCE VERIFIED_AMOUNT
python quota_ledger.py compare --tasks 10 --local 5 --setup 80 --remote 1 --remaining 360 --eligible
```

Settle once, using the provider's units for that reservation. Do not infer a charge from a balance change if other activity or delayed accounting could affect it. The comparison accepts per-task times, one-time setup and remaining capacity in seconds. Use `--expires` only with a verified expiry in seconds for prepaid capacity. Mark work eligible only if it may leave the machine. The output is a planning estimate. It never submits jobs.

## Optional benchmark calibration

`python benchmark_judge.py` is an offline preview. It accepts only the original synthetic q3 kit and uses fixed candidates with a known error. It checks whether an external judge agrees with three reference labels. Local scoring remains authoritative. No project prompts, IDE history or private results can be sent through this command.

For an explicitly approved live calibration, prepare a separate private folder outside Git, set `umask 077`, then use the [official benchmark CLI](https://github.com/Kaggle/kaggle-cli/blob/main/docs/benchmarks.md) to run `kaggle benchmarks init` there. Keep its temporary environment file private (mode 600). Verify the proxy host, model, prices and remaining quota. From the project root, supply `--submit --env-file PATH --run-id UNIQUE_ID --model ALLOWED_MODEL --max-usd REQUEST_ALLOWANCE` to the preview command. Use the exact model ID from that temporary file. The adapter only accepts HTTPS subdomains of kaggle.com. Other hosts require review.

The controller requests at most 128 output tokens once. The request allowance is an operator estimate and cannot enforce the provider's final price. Local defaults are USD 3 per UTC day, USD 90 per UTC month and USD 10 kept in reserve. The account's available daily and monthly balances also apply. Missing quota, expiry, an unsupported model or a repeated ID prevents inference. A failed evaluation never changes accepted local answers.

## Preparation and explicit submission

```sh
python cloud.py colab benchmarks/v2/q3.json .runs/c1 --seconds 240 --max-units 0.25
python cloud.py kaggle benchmarks/v2/q3.json .runs/k1 --owner YOUR_ACCOUNT --seconds 240
```

These commands only prepare files. Use the actual lowercase owner slug, or set `KAGGLE_USERNAME`. A prepared folder without the owner cannot be submitted. The smoke profile runs up to five short prompts using CUDA, a pinned public Qwen2.5 1.5B Instruct safetensors checkpoint and the runtime's Transformers package. Test actual GPU allocation, receipt import and cleanup before trying heavier models. This probe cannot establish the throughput of 14B or 32B models.

The following commands consume quota. Submit only one explicitly approved folder at a time.

```sh
python cloud.py submit .runs/c1
python cloud.py status .runs/c1
python cloud.py submit .runs/k1
python cloud.py status .runs/k1
python cloud.py collect .runs/k1 --wait 120
```

A fresh job can also be prepared and submitted in one command using `--submit`. The local controller stores its intent in `job.json` before making a request. Never recreate the job directory after a lost reply. Reconcile the same ID with `status` and `collect`. If interrupted after a session is allocated, check `colab sessions` and stop only the matching session with `python cloud.py stop .runs/c1`. An unlabelled orphan requires manual review. No command stops all sessions.

Colab requests a T4, refuses to start alongside existing assignments, compares the observed burn rate with the requested duration, retrieves a receipt and attempts shutdown even on errors. The compute-unit guard estimates cost after allocation. Provisioning, network delays, CLI timeouts, delayed balances and failed cleanup can affect billing. Verify assignment count and rate after the test. A hard kill or host power loss can interrupt cleanup.

Kaggle uploads only the generated worker and private kernel metadata, then records the returned version. The accelerator request is NvidiaTeslaT4. Polling has a bounded wait and backs off on transient errors. The remote timeout is independent of the local polling deadline. The [kernel CLI](https://github.com/Kaggle/kaggle-cli/blob/main/docs/kernels.md) used for testing has no stop command. Cancel a running job in Kaggle if necessary. Only terminal state confirms that the run ended. A private notebook remains in the account.

## Results and recovery

The collector accepts only a matching receipt, validates task IDs and nonempty answers, and never overwrites an accepted local answer. A valid partial receipt keeps unfinished IDs in `missing.json`. Check the private receipt for GPU details, attempted models, timing, error classes and token counts. A successful response still needs a quality check. With the remote run stopped, resume only outstanding tasks locally.

```sh
WORKERS=gpu,npu python cloud.py local .runs/k1
python batch.py .runs/k1 --status
```

## Hybrid batches

Partition a manifest by explicit ID before disclosing anything. This example only writes private files. Omit a provider flag to leave it inactive. The remaining IDs stay local even when a remote GPU is idle.

```sh
python hybrid.py prepare .runs/mixed benchmarks/v2/q3.json --colab q02 --kaggle q01 --owner YOUR_ACCOUNT
python hybrid.py status .runs/mixed
```

Inspect both child folders and costs. Only the respective child scripts and the private Kaggle metadata are submitted. With approval, `WORKERS=gpu,npu python hybrid.py submit .runs/mixed --wait 240` starts the local work and the selected remote partitions concurrently. This can consume both providers' quotas. The wait applies to Kaggle polling. Keep the controller running. Colab is supervised in the foreground for Ctrl+C cleanup. On interruption, verify any remote assignments.

Use `WORKERS=gpu,npu python hybrid.py resume .runs/mixed` to reconcile the same run. This never provisions new GPUs. A provider blocked at preflight or confirmed stopped can yield unfinished tasks to the local pool. An uncertain submission stays pending until reconciled. A provider without confirmed shutdown keeps the batch partial even with all answers collected. The root results preserve accepted answers by ID. Run `quality.py` on a synthetic batch to check correctness separately.

Kaggle polling can stop before the kernel ends. Its CLI cannot cancel a granted job. Check the notebook and use `resume` after completion. For an interrupted Colab job, resume attempts collection and stops only the managed session. Use the individual job controls if operator review is necessary. A job that loses its final response can require a local retry after shutdown. The Ollama worker checkpoints request start and completion separately. An interrupted attempt with unknown success provides no evidence of a valid answer.

## Larger experiments

Use `--profile compact` to validate the loopback Ollama path with Qwen3 4B on one GPU at 4K. Load time and reported GPU residency are collected separately. Use `--profile ollama` for one loopback-only process per usable GPU, each with a single active request and an 8192-token context. The first compatible T4 targets Qwen3 14B, the second targets 8B. Use `--profile split` for a separate experiment spreading a 32B model over two compatible GPUs. Device selection is heuristic. The worker verifies the Linux Ollama archive against its pinned SHA-256, needs zstd or package installation rights, and downloads model weights. Allow for installation, storage, network access and load time when setting an explicit budget. No Redis, API proxy, public tunnel or permanent daemon is involved.

## Quality checks on the synthetic kit

Use `python quality.py .runs/c1 q3` to distinguish exact JSON, correct answers after Markdown cleanup, incorrect answers and outstanding IDs. The evaluator checks the original manifest against the reference kit. For selective repair, use `WORKERS=gpu python quality.py .runs/c1 q3 --recover-to .runs/c1-repaired`. This creates a separate batch, copies only accepted responses and asks local workers to solve the remainder. It never gives them reference answers or executes returned code.

## Capacity Profile and Colab Accelerator Selection

The CLI keeps `--profile smoke` as the conservative default. For separately approved production-style batches, explicitly pass `--profile capacity` (and optionally `--colab-gpu` on Colab):

```bash
python3 cloud.py colab .runs/job-name tasks.json --profile capacity --colab-gpu T4 --seconds 780 --max-units 0.4
python3 cloud.py kaggle .runs/job-name tasks.json --profile capacity --owner YOUR_OWNER --seconds 900 --max-units 0.25
```

- Supported `--colab-gpu` values: `T4`, `L4`, `G4`, `A100`, `H100`.
- `gpu_plan()` selects the largest validated model supported by the free VRAM reported on the actual allocation (`gpt-oss:120b` >= 73 GiB, `qwen3-coder-next:q4_K_M` >= 57 GiB, `qwen3.6:35b` >= 26.5 GiB or split 2x >= 13.5 GiB, `qwen3.6:27b` >= 21 GiB, `qwen3:14b` >= 14 GiB).
- If Colab explicitly refuses an accelerator (`HTTP 400`), `cloud.py` marks `phase="rejected"` and releases the ledger reservation with `actual=0` only after confirming zero active sessions.
- Preload uses up to 300 s (`OLLAMA_LOAD_TIMEOUT=5m`) and records `load_ns`, `eval_ns`, and `done_reason` per request.

## Persistent Warm Colab Sessions

For interactive editor sessions (such as Kilo Code or Antigravity via MCP `colab_infer`), `colab_session.py` maintains a warm Google Colab GPU VM using the official `colab` CLI without public tunnels:

- The first `colab_infer` call allocates the named session (`llm-warm-...`), installs the pinned SHA-256-verified Ollama archive if needed, selects the capacity model for the allocated GPU (`gpu_plan(..., "capacity")`), pins weights in VRAM (`OLLAMA_KEEP_ALIVE=-1`), reserves budget in `quota_ledger.py`, and answers the prompt.
- Subsequent `colab_infer` calls execute directly against `127.0.0.1:11434` inside the warm session (`warm_reused=True`) without repeating setup or model loading.
- A local background watchdog (`colab_session.py --watchdog`) monitors `.runs/ide/colab_warm/session.json` and automatically calls `colab stop` after `43200` seconds (12 hours) by default of inactivity so Compute Unit billing stops cleanly. Each new prompt resets the inactivity window, and `job_stop("colab")` (or `job_stop("all")`) requests release on demand once the active call finishes.
