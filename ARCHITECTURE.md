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
