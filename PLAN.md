# Local-first inference plan

The goal is to complete useful work with fewer paid tokens while protecting quality, privacy and interactive latency. The current reference remains v2.0.0-alpha.1. See [measurements](PROJECT_CONTEXT.md) and [open work](TODO.md).

## Current decisions

Keep Qwen3.5 9B on Vulkan and Qwen3.5 4B on the NPU. Prefer the NPU for simple structured transformations and the GPU for mixed tasks. Exclude Qwen2.5-Coder 7B from active routing and do not preload or switch to it. Preserve installed alternatives. A different model on the same GPU competes for the same memory and compute.

Antigravity or Cline can direct work using their selected model. The Python coordinator only controls requests submitted to the project. It runs on the CPU. It schedules work, handles retries and checkpoints, and performs static checks in the graph. Planning and clarification use registered inference endpoints. There is no separate coordinator model or persistent background queue.

## Step 2 implemented on v2.0-local-routing

Batch jobs accept an explicit worker, a task type, or a lightweight prompt heuristic in that order. The graph uses known artifact types. The existing dispatcher reserves preferred work before letting free workers take other pending jobs. No CPU model or arithmetic engine is running. See [routing behavior](README.md#local-routing).

## Step 3 implemented

Local batch and LangGraph requests record token usage and estimated API fees. Actions publishes a CPU probe and reviewed benchmark aggregates. Keep actual invoices and private workloads separate.

## Step 4 local queue

The optional SQLite consumer accepts explicit work, stores each result, prioritizes new tasks when a device becomes free and stops gracefully. See [queue commands](README.md#local-sqlite-queue). It has no automatic startup, remote lifecycle management or memory-pressure admission control.

## Next experiments, pending approval

1. Measure accepted tasks per minute, latency, input and output tokens, actual charges and retries. Estimate savings only against a measured baseline.
2. Keep all eligible workers productive with a queue of approved work. Give interactive requests priority. Use spare capacity for independent tests, documentation checks and reviews. Stop assigning background work when interactive work arrives or memory pressure rises. Deduplicate by task and input version. Avoid synthetic busywork and keep-alive requests. Keep user-managed interactive sessions available until Ctrl+C or explicit shutdown. Add an inactivity timer later. Preserve automatic cleanup for finite managed jobs. A detached batch needs separate lifecycle handling.
3. Evaluate SOLLOL resource signals, GPU Router quota accounting and LiteLLM fallback independently. Keep one retry owner. Distinguish expiring allowances from metered spend. Require explicit provider, data and budget authorization before remote execution. Reconcile ambiguous submissions before retrying.

No cloud activation, persistent service or v2.1 implementation is part of this handoff.
