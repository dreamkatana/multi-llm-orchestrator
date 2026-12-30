# Multi-LLM Orchestrator

Run independent LLM tasks across local hardware and approved cloud providers. The coordinator keeps completed results, retries unfinished work on available workers, and records the model and tokens used. Use the same task manifest to compare quality and latency.

[Project website](https://dreamkatana.github.io/multi-llm-orchestrator/) · [Architecture](ARCHITECTURE.md) · [Contributing](CONTRIBUTING.md) · [Validation report](docs/validation.md)

## Start locally on Linux

You need Python 3.11 or later and Git. Run all commands from the repository root. Start a local OpenAI-compatible server only when you are ready for real inference.

```bash
git clone https://github.com/dreamkatana/multi-llm-orchestrator.git
cd multi-llm-orchestrator
python3 -m venv .venv
source .venv/bin/activate
python --version
python -m pip install -r requirements.txt
```

**Offline tests.** Run `python -m unittest -v`. The suite uses simulated inference endpoints.

Defaults match the reference AMD setup below. For other servers, export the complete URL and model identifier using [the example settings](.env.example). Select only the workers you have running.

For the default GPU server, check the loopback model list with `curl --fail http://127.0.0.1:8088/v1/models`. An HTTP success confirms that the endpoint responds. Run the example below to exercise inference. See the [operating guide](docs/guides/operations.md) for the launcher and editor setup.

| Worker | Default chat endpoint | Default model ID |
|---|---|---|
| GPU | `http://127.0.0.1:8088/v1/chat/completions` | `qwen3.5-9b` |
| NPU | `http://127.0.0.1:13305/api/v1/chat/completions` | `qwen3.5-4b-FLM` |

| Action | Command |
|---|---|
| First real inference with the GPU | `WORKERS=gpu python batch.py .runs/first-run --tasks tasks.example.json` |
| Check progress | `python batch.py .runs/first-run --status` |
| Resume the same manifest | `WORKERS=gpu python batch.py .runs/first-run` |

Inspect `.runs/first-run/results.json`. Use a new folder for a new manifest. Select `WORKERS=npu` for NPU alone or `WORKERS=gpu,npu` for both.

## Choose a workflow

| Goal | Entry point |
|---|---|
| Run or resume a finite manifest | [`batch.py`](docs/guides/operations.md) |
| Keep a private local queue with priorities | [`task_queue.py`](docs/guides/operations.md#local-sqlite-queue) |
| Send work from Cline or Antigravity | [Editor setup](docs/guides/operations.md#editor-clients) |
| Use reviewed local and free models through OmniRoute | [Gateway workflow](OMNIROUTE.md) |
| Pick explicit task IDs for finite Colab or Kaggle jobs | [Cloud operations](CLOUD_PROVIDERS.md#hybrid-batches) |
| Repeat a controlled benchmark | [Benchmark plan](benchmarks/v2/Plano_Benchmark_LLM_v2.md) |

**Cloud approval is required.** Obtain approval for the selected provider and exact task IDs before submitting project input. Keep prompts, credentials, editor configuration, receipts and generated outputs in private directories. Generated code requires isolated validation. Quota and cost decisions are manual.

## Give this README to a coding assistant

> Read AGENTS.md. Check Python and run the offline suite from the repository root. Report which local endpoints answer before doing inference. Use only a confirmed local worker for the first example. Ask before sending any project input to a remote provider. Show the run folder, worker and any pending task IDs.

See [the measurements](docs/validation.md) for what was tested and [the historical v1 reference](docs/history/v1.md) for the original workflow.
