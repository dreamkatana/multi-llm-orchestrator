# Multi-LLM Orchestrator · 2.0.0-alpha.1

This experimental branch adds a fault-tolerant scheduler, local editor tools, resumable background batches and [finite cloud jobs](CLOUD_PROVIDERS.md#hybrid-batches) with explicit per-provider task selection. The [main branch](https://github.com/dreamkatana/multi-llm-orchestrator/tree/main) retains the original implementation. [Compare main and v2.0](https://github.com/dreamkatana/multi-llm-orchestrator/compare/main...v2.0).

## Run locally

Use Python 3.11 or later from the repository root, preferably in a virtual environment. Start the local inference servers available on your machine. If you need custom settings, copy `.env.example` to `.env` only if `.env` does not already exist. Colab stays inactive when its URL is empty.

```sh
python -m pip install -r requirements.txt
python -m unittest -v
export WORKERS=gpu,npu
python batch.py .runs/demo --tasks tasks.example.json --background
python batch.py .runs/demo --status
```

Set `WORKERS` to `gpu` or `npu` if only one server is available. The first batch command creates a new run directory. The PID confirms that the background process started. Check `.runs/demo/worker.log` and `.runs/demo/results.json` for progress and completion.

To resume after a failure, run `python batch.py .runs/demo --background` without `--tasks`. Keep the manifest and results together and leave the manifest unchanged once the batch starts. A lock file prevents two coordinators from running in the same directory. Keep the machine and servers running. After a reboot, resume the batch manually.

Run `python langgraph_pool.py` to try the six-artifact workflow. This alpha uses static validation, which cannot verify that the generated endpoint responds. Only `batch.py` supports resuming by task ID.

See the [architecture](ARCHITECTURE.md), [cloud providers](CLOUD_PROVIDERS.md), [project context](PROJECT_CONTEXT.md), [roadmap](ROADMAP.md), [task list](TODO.md), and [agent instructions](AGENTS.md).

## Local routing

For local-only runs, set `WORKERS=gpu,npu`. Use the 9B Qwen3.5 Vulkan server and the 4B Qwen3.5 FLM server. The router uses the configured endpoints without loading a classifier or switching models.

A batch item can declare `task_type`. The following example uses synthetic tasks.

```json
[
  {"id":"a","task_type":"data","prompt":"Return the unique values of [1,1,2] as JSON."},
  {"id":"b","task_type":"code","prompt":"Write a Python function that adds two numbers."}
]
```

- An explicit `worker` takes precedence. Valid task types are `code`, `math`, `planning` (GPU) and `data`, `documentation`, `classification` (NPU).
- Without either field, simple English and Portuguese patterns look for code or arithmetic first, then structured data or documentation. Ambiguous requests remain unassigned if no pattern matches. Prefer explicit types for mixed tasks.
- Preferences are soft. A free worker may take another worker's pending task. Restrict `WORKERS` to enforce placement or privacy boundaries. The result records the actual worker.
- LangGraph prefers an enabled Colab endpoint for planning and backend work. In local mode it prefers the GPU for these steps and code, and the NPU for data and documentation. IDE requests only pass through these rules when the IDE invokes the project.

## Optional LiteLLM transport

Direct HTTP is the default. For SDK compatibility, install `requirements-optional.txt` in a dedicated environment and set `NPU_BACKEND=litellm` or the corresponding worker variable. Use the same complete OpenAI chat URL without query parameters. The client pins the destination, disables redirects, reads the packaged cost map and leaves retry decisions to the coordinator. Only explicitly configured workers are enabled. The default list is `gpu,npu`.

Requests rejected with HTTP 400, 413 or 422 stay unresolved without disabling the worker for independent tasks. Authentication failures, 429s, timeouts, empty responses and server errors remove that worker for the current drain. Failure categories are recorded without provider response text.

## Local SQLite queue

Submit only approved manifests. Use a private directory under `.runs/` for each queue. The database contains task text and answers. Run the following from the repository root with the local servers available.

```sh
export WORKERS=gpu,npu
python task_queue.py .runs/work add tasks.example.json --priority 2
python task_queue.py .runs/work run --watch
```

A second terminal can add work, check progress or export a snapshot during execution.

```sh
python task_queue.py .runs/work status
python task_queue.py .runs/work export
python usage.py .runs/work
```

- Priorities range from P0 (urgent) to P4 (opportunistic), default P2. The consumer selects the highest priorities first and uses insertion order to break ties. Device preferences apply within the selected group. New work does not interrupt an active request.
- Drop `--watch` to drain once. Watch mode checks for new work every second without generating requests while idle. Ctrl+C or SIGTERM requests a graceful stop after active requests finish. It leaves the inference servers running. Start the same command after a reboot to resume.
- One consumer holds a lock per directory. Each answer commits independently. Reusing an identical task ID and payload can raise its priority without duplicating work. Changed payloads require new IDs. A crash before commit can repeat an external request. Export writes `queue-results.json`.
- Only loopback GPU/NPU endpoints are accepted. A failed worker stays offline for the current drain. If all fail, the consumer exits with code 2. Inspect pending IDs with `status` and restart after recovery. No system service or cloud job is installed.

## Local capacity

`python capacity.py` shows available RAM, swap, memory pressure, zram, driver-reported GPU memory and recent endpoint health when available. Integrated GPU memory can overlap system RAM. Do not add these figures together to estimate physical capacity.

All metered requests in a checkout share one slot per local port. An interactive waiter reserves the next turn. Active requests finish normally. Other checkouts can opt into the same locks with a common private `POOL_STATE_DIR`. The default is `.runs/runtime/`. Keep lock files on a local filesystem. Independent programs outside the coordinator can still compete with it.

- `POOL_WAIT_SECONDS` bounds the slot wait, default 30. A busy or cooling endpoint can yield to another worker. A skipped request consumes no tokens.
- Set `POOL_COOLDOWN_SECONDS` to pause a failed local server across batches. The default 0 keeps immediate manual recovery available. Invalid inputs never put a server on cooldown.
- On Linux the queue defers P3 and P4 below `POOL_MIN_AVAILABLE_MIB` (1536 by default) or above `POOL_MAX_PRESSURE` (5 percent memory PSI some, 10-second average). Missing readings do not trigger this deferral. These initial thresholds are tunable. The foreground drain reports remaining work with exit code 2. Watch mode rechecks after one second.

## Editor clients

The two local interfaces share the registered GPU/NPU workers, slot limits and private usage records. They never provision a cloud job. Start the model servers first. Neither interface executes generated code or tool calls. The client decides what to do with the returned text and may send it to its own model. Check the client's privacy settings and inspect tool requests before approving any action.

### Cline

Run `WORKERS=gpu,npu python ide_server.py` from the repository root. In [Cline's OpenAI Compatible settings](https://docs.cline.bot/provider-config/openai-compatible), set the base URL to `http://127.0.0.1:8765/v1`, use the private value in `.runs/ide/key` and choose model ID `auto`. The bridge generates a local key on first use and never prints it. Keep the key private. Ctrl+C stops the bridge. The model servers remain under your control.

The loopback API supports authenticated `GET /v1/models` and `POST /v1/chat/completions`. The `gpu` and `npu` model IDs are soft preferences. To restrict routing, start with a single entry in `WORKERS`. The response header `X-Local-Worker` identifies the device. Text history, function calls and a single completion are supported. Images and arbitrary provider parameters are outside this subset. The limits are 512 KiB per request and 4096 requested output tokens. Fit the full history and output in the model's actual context window. SSE chunks are emitted after a complete answer so fallback cannot duplicate a partial answer.

### Antigravity

Install `requirements-optional.txt` into a separate virtual environment. Merge this entry into your [Antigravity MCP configuration](https://antigravity.google/docs/mcp/?tab=ide), replacing both absolute paths. Keep existing server entries. The editor starts the subprocess directly. The HTTP bridge is independent.

```json
{
  "mcpServers": {
    "local-inference": {
      "command": "/absolute/path/to/venv/bin/python",
      "args": ["/absolute/path/to/multi-llm-orchestrator/ide_mcp.py"],
      "env": {"WORKERS": "gpu,npu"}
    }
  }
}
```

`local_status` reads passive memory and health data. `local_infer` accepts a list of one to eight independent text prompts, a token limit and an optional worker preference. It returns answers and pending indices. The IDE retains responsibility for planning. Requests to its own planning model can still consume tokens. Local usage records omit prompt and answer text. Review them with `python usage.py .runs/ide`.

## Token accounting and metrics

Each local batch or graph appends one private `usage.jsonl` record per completed HTTP attempt, including failures and retries. The log contains worker, model, elapsed seconds, success, reported token counts and estimated USD. It excludes prompts, answers, URLs and keys. Resume skips saved successes. An interrupted request may be missing from the log.

Set both `<WORKER>_INPUT_USD_PER_MILLION` and `<WORKER>_OUTPUT_USD_PER_MILLION` before inference for flat-rate estimates. Use zero only for known zero API fees. Missing prices or token counts leave the charge unknown. Change rates when switching models. This estimate excludes electricity, subscriptions, caching discounts and other billing adjustments.

```sh
python usage.py .runs/demo
python usage.py pool_output_lg
python metrics_page.py
```

The first two commands group records by worker and model. Token totals include reported values only. Check `incomplete_usage` and `unpriced` before interpreting `priced_usd`, which sums only priced attempts. Request seconds may overlap. Successful transport and nonempty output do not establish correctness. Savings require a comparable paid baseline.

The [Actions workflow](.github/workflows/metrics.yml) runs offline tests after dependency installation and measures CPU routing without inference. Download the `routing-metrics` artifact for the standalone HTML page or open `build/metrics.html` after the last command above. Only reviewed synthetic aggregates and the CPU probe appear in the report. The v1 Pages dashboard stays independent.

## Historical v1 reference

The measurements, hardware descriptions, and instructions below apply to the original release. The v1 reference scripts are `bench_matrix.py` and `worker_pool_demo.py`. For v2, follow the local setup above and use `batch.py` with the [v2 benchmark kit](benchmarks/v2/).

# Multi-LLM Orchestrator (LangGraph + Work-Stealing Pool)

Heterogeneous multi-LLM orchestration combining **Remote Cloud GPU (OpenAI-compatible)**, **Local iGPU (AMD Radeon 860M via Vulkan)**, and **Local NPU (AMD XDNA 2 via FastFlowLM)** in a unified **Work-Stealing** worker pool with **LangGraph** state management and automatic **Clarify/Retry** routing.

## Key Results (Measured)
- **3.39x Speedup** on 12 tasks: **41.44s** (`40.92 tok/s`) with Full Parallel + Work-Stealing vs `140.29s` (`13.69 tok/s`) Sequential GPU.
- **Peak Throughput**: **48.68 tok/s** on 30 tasks (`max_tokens=320`, `7,336 tokens`, 7 stolen tasks).
- **Fault Tolerance**: Survived a local GPU OOM kill during a heavy 30-task run by automatically routing remaining tasks to Colab + NPU; tuning GPU context to `4K` + `zram` (`zstd`) eliminated OOMs completely (0 errors).

See the interactive dashboard in [`docs/index.html`](docs/index.html) (ready for **GitHub Pages**).

## Architecture
1. **Planner (`colab` / `qwen3:14b`)**: Breaks a goal into small, independent tasks.
2. **Work-Stealing Pool (`colab` + `gpu` + `npu`)**: Each worker pulls from its own queue and steals from slower/failed peers when idle.
3. **Clarify Node**: If any worker returns a doubt/error, the task is routed for clarification and re-queued.
4. **Aggregator**: Consolidates all outputs into the target directory.

## Quick Start

### 1. Setup Environment
```bash
python3 -m venv .venv
source .venv/bin/activate
pip install langgraph langgraph-cli
```

### 2. Start Local / Remote Endpoints
- **GPU (`:8088`)**: `llama-server` (`Qwen3.5-9B`, `-c 4096 -ctk q8_0 -ctv q8_0`)
- **NPU (`:13305`)**: `lemonade` (`qwen3.5-4b-FLM`)
- **Remote GPU (optional)**: Any OpenAI-compatible `/v1/chat/completions` endpoint configured in `.env`.

### 3. Run LangGraph Studio UI
```bash
langgraph dev
```
Open the Studio UI URL printed in the terminal and submit a `goal` (e.g., `"Create a Python CLI port scanner with tests"`).

### 4. Run the Benchmark Matrix
```bash
python3 bench_matrix.py
```
Results are saved to `docs/benchmark_results.json` and visualized in `docs/index.html`.

### 5. Artifact Graph Checkpoints and Isolated HTTP Check (`langgraph_pool.py`)
With optional `langgraph-checkpoint-sqlite` installed (`requirements-optional.txt`), the workflow can persist SQLite checkpoints in a private folder and resume without repeating already-committed artifacts:

```bash
python3 langgraph_pool.py --run-dir .runs/graph-1 --functional "Build a Python health API"
python3 langgraph_pool.py --run-dir .runs/graph-1 --resume --functional
```

- `--run-dir DIR` stores `checkpoints.sqlite3`, `artifacts.json` (SHA-256 progress fingerprints), `state.json`, and `graph.lock` to prevent concurrent runs on the same folder.
- `--resume` continues from the saved checkpoint and accepts no new goal.
- `--functional` runs the isolated Bubblewrap HTTP check on `backend.py` (`functional.py`) and writes `functional.json`. Generated code is never executed on the host when isolation is unavailable.
- Optional Redis mirroring is disabled by default; set `REDIS_STATE_MIRROR=1` to mirror state under a hashed per-directory key.
