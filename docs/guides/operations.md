# Operating guide

Run the commands below from the repository root. Start the model servers appropriate to your machine.

On Linux, run `bash scripts/start_services.sh` or the root shortcut `bash start_services.sh`. The launcher checks the NPU, starts the editor bridge and runs OmniRoute on loopback if installed on PATH. For GPU startup, place a private Bash launcher at `.runs/runtime/gpu.sh` or set `ORCHESTRATOR_GPU_SCRIPT` to its path. Use `exec` to run the GPU server in the foreground on 127.0.0.1:8088. Keep this terminal open while using Kilo. Check the GPU and gateway readiness messages before sending work. Ctrl+C stops local processes started by this invocation. Logs are under `.runs/runtime/`.

The launcher starts local services by default. Set `ORCHESTRATOR_START_COLAB=1` to opt in to Colab preparation. In that mode the launcher keeps a managed session with a verified A100. If the managed session has another GPU, the launcher waits for the current request lock, verifies release, and requests an A100 in the background. It leaves unmanaged sessions alone. Colab controls the assignment. The launcher waits up to 180 seconds for the A100 request before reporting a timeout. If it rejects the request, the launcher reports the failure and continues with the local services. A Colab startup failure leaves the local services available. Inspect `.runs/runtime/colab.log` for the provisioning result.

The launcher exports `IDE_STATE_DIR` to its children. The default is the repository's `.runs/ide` directory, which the editor MCP uses independently. If you override it, configure the same absolute path in the MCP client. The warm worker publishes its session, model and readiness to `colab_warm/session.json` in that directory. Use `job_status("colab")` to check availability. A ready VM stays warm for 12 hours of inactivity or until `job_stop("colab")`.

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

Direct HTTP is the default. For SDK compatibility, install `../../requirements-optional.txt` in a dedicated environment and set `NPU_BACKEND=litellm` or the corresponding worker variable. Use the same complete OpenAI chat URL without query parameters. The client pins the destination, disables redirects, reads the packaged cost map and leaves retry decisions to the coordinator. Only explicitly configured workers are enabled. The default list is `gpu,npu`.

Requests rejected with HTTP 400, 413 or 422 stay unresolved without disabling the worker for independent tasks. Authentication failures, 429s, timeouts, empty responses and server errors remove that worker for the current drain. Failure categories are recorded without provider response text.

## Local SQLite queue

Use a directory under `.runs/` for each queue. The database stores task text and answers. Run the following from the repository root with the local servers available.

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

The loopback HTTP bridge (`ide_server.py`) uses only the registered local GPU/NPU workers and never provisions a cloud job. The workspace MCP (`ide_mcp.py`) shares the same local slot limits and private usage records, keeps `local_infer` strictly local, and additionally exposes `fleet_infer` plus two-step supervised hybrid job tools (`hybrid_infer`, `job_status`, `job_stop`). Start the local model servers first. Neither interface executes generated code or tool calls. The client decides what to do with the returned text and may send it to its own model. Check the client's privacy settings and inspect tool requests before approving any action.

### Cline

Run `WORKERS=gpu,npu python ide_server.py` from the repository root. In [Cline's OpenAI Compatible settings](https://docs.cline.bot/provider-config/openai-compatible), set the base URL to `http://127.0.0.1:8765/v1`, use the private value in `.runs/ide/key` and choose model ID `auto`. The bridge generates a local key on first use and never prints it. Keep the key private. Ctrl+C stops the bridge. The model servers remain under your control.

The loopback API supports authenticated `GET /v1/models` and `POST /v1/chat/completions`. The `gpu` and `npu` model IDs are soft preferences. To restrict routing, start with a single entry in `WORKERS`. The response header `X-Local-Worker` identifies the device. Text history, function calls and a single completion are supported. Images and arbitrary provider parameters are outside this subset. The limits are 512 KiB per request and 4096 requested output tokens. Fit the full history and output in the model's actual context window. SSE chunks are emitted after a complete answer so fallback cannot duplicate a partial answer.

### Antigravity

Install `../../requirements-optional.txt` into a separate virtual environment. Merge this entry into your [Antigravity MCP configuration](https://antigravity.google/docs/mcp/?tab=ide), replacing both absolute paths. Keep existing server entries. The editor starts the subprocess directly. The HTTP bridge is independent.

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

`local_status` reads passive memory, health data, and current warm Colab session status. `local_infer` accepts one to eight independent local text prompts, a token limit and an optional worker preference, returning answers, pending indices, and per-task latency and token counts. `fleet_infer` delegates up to 16 prompts across local GPU/NPU and reviewed free OmniRoute models (`groq`, `nvidia`, excluding `codex` and `gemini`), falling back to local workers if the gateway is unreachable.

`colab_infer` runs up to 16 prompts on a persistent warm Google Colab GPU session without public tunnels: the first call synchronously provisions the VM, loads Ollama into VRAM (`OLLAMA_KEEP_ALIVE=-1`), starts a local 12-hour (`43200 s`) inactivity watchdog that calls `colab stop` when idle, and returns answers; subsequent calls reuse the warm VM immediately and reset the inactivity timer until closed via `job_stop("colab")` or `job_stop("all")`. `hybrid_infer` runs distributed batches across local/fleet workers and explicit `colab_ids` / `kaggle_ids` immediately in sync-wait mode (`submit=True`, `wait=True` by default; pass `wait=False` for background execution or `submit=False` for dry-run preparation). Set the MCP client tool timeout to at least `900000` ms (15 minutes) to cover cold cloud startups. `job_status` inspects or reconciles managed sessions, and `job_stop` releases Colab assignments, reports Kaggle's kernel URL when manual UI cancellation is needed, and optionally recovers confirmed-stopped partitions locally (`recover_local=True`). Review local usage logs with `python usage.py .runs/ide`.

## Token accounting and metrics

Each local batch or graph appends one private `usage.jsonl` record per completed HTTP attempt, including failures and retries. The log contains worker, model, elapsed seconds, success, reported token counts and estimated USD. It excludes prompts, answers, URLs and keys. Resume skips saved successes. An interrupted request may be missing from the log.

Set both `<WORKER>_INPUT_USD_PER_MILLION` and `<WORKER>_OUTPUT_USD_PER_MILLION` before inference for flat-rate estimates. Use zero only for known zero API fees. Missing prices or token counts leave the charge unknown. Change rates when switching models. This estimate excludes electricity, subscriptions, caching discounts and other billing adjustments.

```sh
python usage.py .runs/demo
python usage.py pool_output_lg
python metrics_page.py
```

The first two commands group records by worker and model. Token totals include reported values only. Check `incomplete_usage` and `unpriced` before interpreting `priced_usd`, which sums only priced attempts. Request seconds may overlap. Successful transport and nonempty output do not establish correctness. Savings require a comparable paid baseline.

The [Actions workflow](../../.github/workflows/metrics.yml) runs offline tests after dependency installation and measures CPU routing without inference. Download the `routing-metrics` artifact for the standalone HTML page or open `build/metrics.html` after the last command above. Only reviewed synthetic aggregates and the CPU probe appear in the report. The historical [v1 dashboard](../v1.html) is preserved.

## Artifact graph checkpoints and isolated HTTP check
With optional `langgraph-checkpoint-sqlite` installed (`requirements-optional.txt`), the workflow can persist SQLite checkpoints in a private folder and resume without repeating already-committed artifacts:

```bash
python3 langgraph_pool.py --run-dir .runs/graph-1 --functional "Build a Python health API"
python3 langgraph_pool.py --run-dir .runs/graph-1 --resume --functional
```

- `--run-dir DIR` stores `checkpoints.sqlite3`, `artifacts.json` (SHA-256 progress fingerprints), `state.json`, and `graph.lock` to prevent concurrent runs on the same folder.
- `--resume` continues from the saved checkpoint and accepts no new goal.
- `--functional` runs the isolated Bubblewrap HTTP check on `backend.py` (`functional.py`) and writes `functional.json`. Generated code is never executed on the host when isolation is unavailable.
- Optional Redis mirroring is disabled by default; set `REDIS_STATE_MIRROR=1` to mirror state under a hashed per-directory key.

## Distributed development

Use the MCP environment from requirements-optional.txt with MCP 1.x. Restart the editor MCP connection after updating the server. Confirm eight tools including orchestrate_goal. Use the same absolute IDE_STATE_DIR for clients sharing a queue. Only share it between trusted clients because job_status can return private answers. A new task has access to the explicit text in its prompt.

The following manifest delegates two tasks locally. Save it outside Git.

```json
{"project":"demo","job_id":"goal-demo-01","workers":["gpu","npu"],
 "tasks":[{"id":"cases","prompt":"List three edge cases for integer parsing.","priority":1},
          {"id":"review","prompt":"Review ambiguity in a positive integer specification.","task_type":"documentation"}]}
```

Submit through orchestrate_goal or run the following from any workspace with absolute paths. The helper submits through stdio MCP. Use the returned ID for subsequent agent work.

```sh
/path/to/mcp/python /path/to/repo/skills/distributed-development/submit.py < manifest.json
```

- A goal string creates a single task. For parallel execution use tasks. Submit up to 64 per call with unique IDs. Reuse the same project and job_id to append. depends_on accepts IDs within this goal and waits for nonempty responses. It never automatically forwards those answers.
- Omit workers on creation to enable nvidia, colab, groq, gpu and npu. An explicit list is a hard boundary. The task worker field is a preference. Default weights in that order are 51, 25, 14, 6 and 4. Set GOAL_WEIGHTS to a JSON object of positive integers to override individual weights. Shares can diverge immediately with different readiness or throughput. Context admission conservatively counts UTF-8 bytes plus output and 128 overhead against GPU_CONTEXT, NPU_CONTEXT, COLAB_CONTEXT (4096) or GROQ_CONTEXT and NVIDIA_CONTEXT (32768).
- GOAL_GPUS defaults to H100,A100,G4,L4,T4. Restrict it to acceptable accelerators. Fallback requires a definitive accelerator refusal and confirmed absence. Conflicting or uncertain assignments require inspection. The warm worker uses gpu_plan with measured free memory. A goal finishing during setup can leave a warm session ready for follow-up. Stop it explicitly when finished. The default inactivity timeout is 43200 seconds.
- Call job_status with job_id alone. On interruption check the private controller.log and remote state. Use orchestrate_goal with project, job_id and resume true. job_stop for a goal prevents new dispatch and allows active calls to finish. Stop shared Colab separately with job_stop("colab") and check job_status("colab"). Never stop another owner's session.
- The private goals directory contains jobs.sqlite3, per-goal JSON and project summaries exported at controller drain. Live status reads SQLite. Startup events have an empty task ID. Busy time measures reserved request intervals including waits. Idle time covers gaps within the goal request window, including time before a worker joined and time serving other goals. Parallelism measures overlapping requests. Stolen counts successful nonpreferred placements. Token sums cover available counts only. No correctness or savings are inferred.
- For one isolated Kilo CLI run with an explicit goal ID, import its private JSONL after the controller drains. Run `python goals.py /absolute/IDE_STATE_DIR/goals --kilo-events < events.jsonl`. Only counters are imported. Without client events coordinator usage remains unknown.

### Agent activation

Install the skill by linking the repository's skills/distributed-development directory into ~/.agents/skills for [Kilo](https://kilo.ai/docs/customize/skills) and [Codex](https://developers.openai.com/codex/skills), and ~/.gemini/config/skills for [Antigravity](https://antigravity.google/docs/skills/?tab=ide). Register the same ide_mcp.py server in each client's global MCP configuration.

[Kilo goals](https://kilo.ai/docs/code-with-ai/agents/goals) provide autonomous continuation. [Workflows](https://kilo.ai/docs/customize/workflows), custom agents, global rules and subagents can select instructions and tools. None proves an inference happened. [Kilo plugins](https://kilo.ai/docs/automate/extending/plugins), [Antigravity hooks](https://antigravity.google/docs/hooks/) and [Codex hooks](https://developers.openai.com/codex/hooks) are client-specific integration points. For deterministic activation use the explicit manifest helper as the first workflow step and check its receipt before continuing. This avoids intercepting unrelated prompts. Normal /goal usage remains model-directed.
