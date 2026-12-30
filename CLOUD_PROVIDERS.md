# Finite cloud jobs

Use Python 3.11+ from the repository root. Local batch, SQLite and IDE modes require no cloud credentials. No tests invoke live vendor CLIs. Keep each job in its own private, ignored directory under `.runs/`. The generated Python file contains the prompts. Only submit data you explicitly intend to disclose to that provider. CLI history may retain script contents.

## Setup and quota checks

Install the [official Colab CLI](https://github.com/googlecolab/google-colab-cli) separately on Linux or macOS. Install the [Kaggle CLI](https://github.com/Kaggle/kaggle-cli) in a separate environment. Optional dependencies are listed in `requirements-optional.txt`. The client looks next to the active Python executable and on PATH. Use `COLAB_CLI` or `KAGGLE_CLI` to point to a specific executable. Authenticate interactively with the vendor outside the controller. Never paste tokens into a task, a Git file or an issue.

```sh
python cloud.py quota colab
python cloud.py quota kaggle
python cloud.py quota benchmarks
```

Quota readings are live. GPU hours, compute units and benchmark credits are separate. Missing quota, insufficient capacity or unknown formats prevent a new submission. For Colab, use an eligible paid account with a positive balance, review the [managed runtime rules](https://research.google.com/colaboratory/faq.html) and leave other sessions untouched. For Kaggle, review the [acceptable use policy](https://www.kaggle.com/aup) and confirm access to private GPU notebooks and Internet before testing.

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

## Larger experiments

Use `--profile compact` to validate the loopback Ollama path with Qwen3 4B on one GPU at 4K. Load time and reported GPU residency are collected separately. Use `--profile ollama` for one loopback-only process per usable GPU, each with a single active request and an 8192-token context. The first compatible T4 targets Qwen3 14B, the second targets 8B. Use `--profile split` for a separate experiment spreading a 32B model over two compatible GPUs. Device selection is heuristic. The worker verifies the Linux Ollama archive against its pinned SHA-256, needs zstd or package installation rights, and downloads model weights. Allow for installation, storage, network access and load time when setting an explicit budget. No Redis, API proxy, public tunnel or permanent daemon is involved.

## Quality checks on the synthetic kit

Use `python quality.py .runs/c1 q3` to distinguish exact JSON, correct answers after Markdown cleanup, incorrect answers and outstanding IDs. The evaluator checks the original manifest against the reference kit. For selective repair, use `WORKERS=gpu python quality.py .runs/c1 q3 --recover-to .runs/c1-repaired`. This creates a separate batch, copies only accepted responses and asks local workers to solve the remainder. It never gives them reference answers or executes returned code.
