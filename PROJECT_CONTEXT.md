# Antigravity and Codex handoff · 2026-12-30

See [PLAN.md](PLAN.md) for active decisions and [the validation report](docs/validation.md) for results. The ignored `.runs/advance/` handoff records machine-specific state. Check the CLI and controller before operating an existing job.

- The workspace MCP (`ide_mcp.py`) exposes `local_status`, `local_infer`, `fleet_infer`, `colab_infer`, `hybrid_infer`, `job_status` and `job_stop`. Both the Antigravity CLI and Kilo Code verified live tool execution across local hardware and the OmniRoute gateway. The older global plugin selects different models; keep it independent of this project's routing.
- The GPU-only launcher reproduces the local Vulkan settings at 4K with reasoning off. The legacy full-stack shell script can change the NPU model. The real system service is `lemond.service`. A status response describes the configured models and passive health, not proof of an active inference server.
- Local direct HTTP and LiteLLM both scored 3/3 on the NPU. The single samples took 3.60 and 5.84 seconds, including SDK initialization. Keep direct HTTP as the default. The real local editor transports scored 3/3 across the HTTP client and MCP SDK.
- A CUDA probe on Colab T4 with Qwen2.5 1.5B returned three responses, one correct after formatting cleanup. Selective GPU repair reached 3/3. Short cold Ollama runs reached inference without saved answers. Always distinguish startup, completed responses and accepted answers. See [cloud operations](CLOUD_PROVIDERS.md).

## Local benchmark · 2026-12-29

Use [PLAN.md](PLAN.md) for current priorities. The earlier notes below describe the starting point. Branch v2.0 at 5a4850f preserves the Python reference from 71d29aac. Keep private logs under the ignored `.runs/benchmark/` directory.

- Local JSON matrix, 45 batches and 1,080 tasks. GPU and combined modes each scored 360/360. NPU alone scored 299/360. All 61 errors were incorrect totals. The combined q30 median was 34.49 seconds. The GPU used a 4096-token context with reasoning disabled. Lemonade served Qwen3.5 4B on the NPU.
- Legacy workloads, 38 completed batches and 780 responses. With both devices and 30 tasks at 160 tokens, median time was 144.41 s on main and 123.05 s on v2 across four runs each. Output lengths differed. Checks were structural. The user stopped the campaign. Do not combine these figures with the JSON matrix.
- Short v2 screen, one batch per model. The JSON cases were q01, q02, q06, q12 and q15. Three small Python functions were checked by syntax tree equality without execution. Scores are specific to these cases.

| Model | Backend | Data / 2 | Arithmetic / 3 | Python / 3 | Batch seconds |
|---|---|---:|---:|---:|---:|
| Qwen3.5 9B | Vulkan | 2 | 3 | 3 | 12.76 |
| Qwen3.5 4B | FLM | 2 | 0 | 3 | 10.41 |
| Qwen2.5-Coder 7B | Ollama | 2 | 0 | 3 | 28.09 |
| Phi-4 Mini 4B | FLM | 1 | 0 | 3 | 11.89 |

Ollama started cold and reported the Coder weights in GPU memory. Its first response took 18.3 s including loading. Other servers were already loaded before timing. These durations cannot rank steady-state speed. No requests were pending. No remote inference was used.

## Historical starting point

The v1 reference is commit `7681dcd`. It used LangGraph, three deques and optional local Redis state. The original README reported 41.44 s versus 140.29 s across 12 tasks and a peak of 48.68 tokens/s. These are historical figures with different workloads. A 4K context and zram helped manage the Radeon 860M's shared system memory. The reference local stack pairs llama-server Vulkan on port 8088 with Lemonade and FastFlowLM on port 13305.

The original private cloud launcher used Ollama and a public temporary tunnel. Its watchdog stopped the tunnel after an hour of inactivity. The current finite jobs use private provider lifecycle controls and inspect memory per device. The old launcher and credentials remain outside version control.

## Development branch

The eighth MCP tool, orchestrate_goal, shares an asynchronous SQLite scheduler between clients. Use the distributed-development skill and check actual inference events. The [operating guide](docs/guides/operations.md#distributed-development) covers submission, resume and shutdown.
