# Architecture

The coordinator takes finite task manifests and returns durable answers. The repository also provides a local queue, an example LangGraph workflow and editor interfaces.

```mermaid
flowchart LR
    Client["CLI or editor"] --> Scheduler["CPU scheduler"]
    Scheduler --> Local["Local GPU or NPU"]
    Scheduler --> Gateway["Explicit OmniRoute models"]
    Scheduler --> Jobs["Finite Colab and Kaggle jobs"]
    Local --> Results["Results and validation"]
    Gateway --> Results
    Jobs --> Results
```

## Control and execution

- `resilient_pool.py` reads worker names from `WORKERS` and resolves their model, full OpenAI-compatible chat URL, optional credential and timeout. Environment variables override the repository's private `.env`. Direct HTTP supports loopback or remote HTTPS.
- The scheduler reserves preferred work before idle workers can take other pending tasks. It can reassign a failed request to an available worker. A malformed request leaves other tasks eligible. The dispatcher rejects empty replies and bounds its attempts.
- The optional [reviewed gateway mode](OMNIROUTE.md) passes explicit model identifiers to OmniRoute and restricts arithmetic to eligible devices. The loopback HTTP editor bridge uses the local registry, while the workspace MCP (`ide_mcp.py`) keeps `local_infer` strictly local and exposes separate `fleet_infer` and two-step `hybrid_infer` / `job_status` / `job_stop` tools. Gateway auto routing remains a separate choice.
- [Hybrid jobs](CLOUD_PROVIDERS.md#hybrid-batches) give Colab and Kaggle only explicitly selected task IDs. Each partition records its intent and remote identity before collection. An uncertain reply can represent accepted work, so reconciliation uses that identity. Colab cleanup is supervised and Kaggle is checked for a terminal state.

## Persistence and validation

- `batch.py` writes `results.json` atomically and resumes the same immutable manifest. A lock prevents multiple controllers using one run folder. A crash between remote completion and persistence can still cause repeat work.
- `task_queue.py` orders a private SQLite queue by priority, deduplicates unchanged tasks, and pauses lower-priority work under local memory pressure. Foreground requests get priority at the endpoint lock after the active request completes.
- `langgraph_pool.py` demonstrates planning, generation, validation and bounded clarification. The optional SQLite checkpointer resumes graph work. Functional HTTP checks run in Bubblewrap on Linux when available. They have separate results from syntax checks.
- Token and timing logs stay private. The public report reads only reviewed aggregates. Provider usage and release state are checked independently of answer quality.

See [the contributor map](CONTRIBUTING.md#where-to-start) and [operating guide](docs/guides/operations.md).

## Distributed development goals

All MCP processes using the same private IDE_STATE_DIR share one SQLite queue in goals/. The controller takes a filesystem lock, opens the task_queue jobs table, and records goal policy and attempts alongside it. Each transaction selects ready tasks across projects. Active futures reserve their IDs and worker slots. A successful answer and its event commit together. Inputs are immutable within a goal except for priority promotion. Interrupted work can repeat externally before a commit. Resume explicitly after inspecting status.

The scheduler starts gateway discovery and warm Colab provisioning in parallel with local work. It polls for new arrivals every 150 ms while waiting. Within a priority it considers tasks with fewer eligible workers first. A worker hint and fewer previous failures take precedence over a score based on configurable weight, task specialization, reviewed fleet quality when available, last latency and previous assignments. An idle eligible worker can take pending work immediately. The scheduler retries at most twice per task and worker per drain with a one second cooldown. It defers P3 and P4 locally under memory pressure. Responses remain untrusted.

SQLite fits a single host with remote inference endpoints. [Redis Streams](https://redis.io/docs/latest/develop/data-types/streams/) would add pending entry ownership, acknowledgement, stale claim and duplicate handling. Reconsider them for independent controllers on multiple hosts. Existing local CLI queues, LangGraph artifact checkpoints and finite hybrid manifests keep their own explicit lifecycles. No controller imports private historical work into a new goal.

The [reuse review](ROADMAP.md) informed this design. The existing provider identity checks and capacity slots cover the relevant GPU Router and SOLLOL patterns. The existing LiteLLM adapter, LangGraph checkpointer and explicit OmniRoute catalog remain usable without adding a routing dependency or nested retry policy.
