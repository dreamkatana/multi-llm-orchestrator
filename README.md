# Multi-LLM Orchestrator

Run independent LLM tasks across local GPUs and NPUs, reviewed OmniRoute models and warm Google Colab. The MCP server and CLI keep completed results, retry unfinished work on available workers and record the actual models and tokens used.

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
| Delegate a development goal through MCP | [Distributed development](docs/guides/operations.md#distributed-development) |
| Send work from an editor | [Editor setup](docs/guides/operations.md#editor-clients) |
| Use reviewed local and free models through OmniRoute | [Gateway workflow](OMNIROUTE.md) |
| Pick explicit task IDs for finite Colab or Kaggle jobs | [Cloud operations](CLOUD_PROVIDERS.md#hybrid-batches) |
| Repeat a controlled benchmark | [Benchmark plan](benchmarks/v2/Plano_Benchmark_LLM_v2.md) |

Keep credentials, editor configuration, receipts and generated outputs in ignored directories (`.runs/`, `.env`). Generated code requires isolated validation before execution.

## Delegate from an editor

Register `ide_mcp.py` in Kilo Code, Antigravity or Codex and use the `distributed-development` skill. The `orchestrate_goal` tool accepts independent tasks, returns a goal ID immediately, and lets you append more work to the same queue. Use `job_status` to check workers, results and telemetry.

On Linux, `bash start_services.sh` starts the configured local services and requests a warm Colab A100 in the background. Set `ORCHESTRATOR_START_COLAB=0` for local startup only. See the [operating guide](docs/guides/operations.md) for the session replacement policy, the 12-hour inactivity window and editor setup.

## Give this README to a coding assistant

> Read AGENTS.md. Check Python and run the offline suite from the repository root. Use the `multi-llm-orchestrator` MCP or CLI workflows across local hardware, the reviewed OmniRoute fleet, Colab and Kaggle as needed. Show the run folder, actual workers/models used and any pending task IDs.

See [the measurements](docs/validation.md) for what was tested and [the historical v1 reference](docs/history/v1.md) for the original workflow.
