# Multi-LLM Orchestrator

[![MCP server](https://img.shields.io/badge/MCP_server-7_tools-225B50)](#connect-an-mcp-client)
[![Python](https://img.shields.io/badge/Python-3.11%2B-306998)](#start-locally-on-linux)
[![License](https://img.shields.io/badge/License-MIT-6545A4)](LICENSE)

**An MCP server and command-line runner for local and cloud LLMs.** Give your coding assistant access to your GPU and NPU, route work through OmniRoute, or run batches on Colab and Kaggle.

Ask your editor to draft a function on the GPU and generate test cases on the NPU. If a worker drops out, the scheduler can reassign unfinished tasks while keeping completed results.

[Connect your editor](#connect-an-mcp-client) · [Run a local batch](#start-locally-on-linux) · [Live site](https://dreamkatana.github.io/multi-llm-orchestrator/) · [Benchmarks](docs/validation.md) · [Contribute](CONTRIBUTING.md)

| MCP tool | What it does |
|---|---|
| `local_status` | Inspect configured models and memory without running inference. |
| `local_infer` | Send independent text tasks to local GPU and NPU workers. |
| `fleet_infer` | Add Groq and NVIDIA through OmniRoute. |
| `colab_infer` | Reuse a warm Colab GPU across requests. |
| `hybrid_infer` | Split a batch across local workers, Colab and Kaggle. |
| `job_status` | Check progress and outstanding tasks. |
| `job_stop` | Release managed Colab sessions and identify Kaggle jobs that need manual cancellation. |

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

## Connect an MCP client

After the setup above, install the Model Context Protocol (MCP) SDK in the active environment. The server communicates over standard input and output. It does not need the HTTP bridge.

```bash
python -m pip install "mcp==1.30.0"
codex mcp add multi-llm-orchestrator -- "$PWD/.venv/bin/python" "$PWD/ide_mcp.py"
```

The second command is for Codex CLI. For [Kilo Code or Antigravity](docs/guides/operations.md#editor-clients), use the same absolute Python and script paths in your client's local MCP settings.

**First check** — Open a new chat and ask:

> Call multi-llm-orchestrator's local_status once. Show the configured models and available memory. Do not start inference or cloud jobs.

Start the model servers before requesting inference. Local tools work without cloud credentials. Cloud calls can send prompts to providers and consume quota. Use `hybrid_infer(submit=False)` for a preview. [Cloud setup](CLOUD_PROVIDERS.md)

## Choose a workflow

| Goal | Entry point |
|---|---|
| Run or resume a finite manifest | [`batch.py`](docs/guides/operations.md) |
| Keep a private local queue with priorities | [`task_queue.py`](docs/guides/operations.md#local-sqlite-queue) |
| Send work from Cline or Antigravity | [Editor setup](docs/guides/operations.md#editor-clients) |
| Use reviewed local and free models through OmniRoute | [Gateway workflow](OMNIROUTE.md) |
| Pick explicit task IDs for finite Colab or Kaggle jobs | [Cloud operations](CLOUD_PROVIDERS.md#hybrid-batches) |
| Repeat a controlled benchmark | [Benchmark plan](benchmarks/v2/Plano_Benchmark_LLM_v2.md) |

Keep credentials, editor configuration, receipts and generated outputs in ignored directories (`.runs/`, `.env`). Generated code requires isolated validation before execution.

## Give this README to a coding assistant

> Read AGENTS.md. Check Python and run the offline suite from the repository root. Use the `multi-llm-orchestrator` MCP or CLI workflows across local hardware, the reviewed OmniRoute fleet, Colab and Kaggle as needed. Show the run folder, actual workers/models used and any pending task IDs.

See [the measurements](docs/validation.md) for what was tested and [the historical v1 reference](docs/history/v1.md) for the original workflow.

## License and attribution

Created by [João Santos (@dreamkatana)](https://github.com/dreamkatana). The [MIT License](LICENSE) permits commercial use, modification and redistribution. Keep the copyright and permission notices in all copies or substantial portions of the software.
