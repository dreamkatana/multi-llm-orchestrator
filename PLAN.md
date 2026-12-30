# Local-first inference plan

**Paused at the user's request on 2026-12-30, 08:19 UTC.** Read the updated private `.runs/advance/HANDOFF.md` before resuming. Keep this plan, TODO.md and the private handoff current after each step. No further submissions. Colab is released. The private Kaggle job was queued when the local collector stopped. Reconcile this job first, without resubmitting.

The user wants **maximum useful work across all available local and cloud resources** (local GPU, local NPU, Colab CU, Kaggle GPU-h, and expiring allowances) so nothing sits idle and quotas are not wasted at renewal. Credentials, tokens and `.env` files always remain strictly out of Git and public tunnels, while normal project tasks are **not** restricted to local-only execution for privacy reasons. The immutable baseline is v2.0.0-alpha.1. The experimental work lives on v2.0-local-routing. See [measurements](PROJECT_CONTEXT.md) and [open work](TODO.md). The machine-specific handoff is in `.runs/advance/HANDOFF.md` when present.

## Operating decisions

1. **Expiry-aware full utilization:** prioritize consuming quotas that expire soonest (e.g., Kaggle GPU-h before renewal, then Colab CU) while keeping Qwen3.5 9B on Vulkan and Qwen3.5 4B on FLM actively draining fast tasks in parallel. Route code, arithmetic and planning toward the GPU/strongest remote model and simple transformations toward the NPU. Do not load Qwen2.5-Coder 7B. The CPU handles classification, scheduling, accounting and validation without running a coordinator model.
2. Keep the editor as planner when using Antigravity. Delegate approved tasks via `multi-llm-orchestrator` MCP and verify actual worker IDs. Cline can instead call the authenticated loopback Chat Completions bridge. No automatic cloud escalation is enabled for either client.
3. The SQLite queue accepts explicit work, deduplicates IDs, commits each answer and prioritizes interactive tasks. Stop assigning low-priority work under memory pressure. Avoid keep-alive requests and synthetic busywork. Preserve user-managed services. Managed cloud batches end after their finite work.
4. Use direct HTTP by default. LiteLLM is an optional transport with retries disabled. The coordinator owns fallback. Check attempt and token records before estimating spend. Report savings only against a directly comparable priced baseline.
5. For approved remote work, prefer the largest validated model supported by the actual allocation. Small models are for connectivity checks only. Verify setup time, GPU residency, task quality, final state and accounting. Avoid public tunnels and automatic paid fallback.
6. Reconcile CLI job IDs and reservations before retrying any interrupted operation. Hybrid manifests explicitly separate what each provider is allowed to see. Do not resubmit a pending job or upload all local tasks to recover a failure.

## Next session

When João resumes work, proceed in this order. The existing remote job and the offline report can progress independently.

1. **Reconcile the existing Kaggle run.** Use the exact folder in the private handoff. Check for an active collector before polling. For `QUEUED`, `NEW_SCRIPT`, `RUNNING` or `CANCEL_REQUESTED`, preserve the reservation and wait with backoff. For `COMPLETE`, `ERROR` or `CANCEL_ACKNOWLEDGED`, use `cloud.py collect` on that same folder. It closes the reservation on a confirmed terminal state. An error or cancellation can return exit code 2. Verify the saved state and ledger before drawing conclusions. A polling timeout is inconclusive.
2. **Update the v2 report offline.** The [Actions workflow](.github/workflows/metrics.yml) runs [metrics_page.py](metrics_page.py) and uploads `build/metrics.html`. Store only reviewed aggregate measurements alongside the existing summary CSVs in `benchmarks/v2/`. Preserve `docs/index.html` and both v1 JSON files. Keep CPU probes, real AMD measurements, cloud runs and simulations separate. Never have CI read private run directories or contact inference providers.
3. **Score the same workload.** Colab T4 with Qwen3 14B returned 5/5 answers and passed 4/5 checks. The three strict JSON cases and isolated HTTP test passed. The scheduler case failed. Total elapsed time was 435.92 s including setup. Warm generation across requests 2–5 was 17.77 tokens/s. Show both figures with their scope. Compare Kaggle only after verifying the actual devices, model residency, missing IDs and results. Record queue wait separately. Never execute generated programs on the host. The five-case workload differs from the original AMD matrix.
4. **Review and verify.** Preserve unfinished changes to the graph, isolated validator and capacity profiles. Document CLI options, check for duplicate submissions and ensure failed workers cannot erase results. The last optional suite passed 78 tests. After changes, run the offline suite and regenerate the report locally. Update [TODO.md](TODO.md) and the private handoff after each step. Report confirmed results, unknowns and next decisions to João before publishing anything.

## Longer-term decisions

Use correct tasks per minute including setup, quality, retries, token use and confirmed cost to decide placement. Reserve large models for work that benefits from them. The current CLI defaults to the small smoke test. Use `--profile capacity` for separately authorized larger jobs. Record the model actually loaded. A requested configuration remains a candidate until it has passed on that hardware.

| Area | Present choice | Future experiment |
|---|---|---|
| Local scheduling | SQLite queue, priority and memory checks | Evaluate SOLLOL-style scoring using latency, free RAM, GPU memory and recent success. Add Redis Streams only if multiple consumers justify it. |
| Recovery | Per-task results, LangGraph SQLite checkpoints and bounded fallback | Compare failure recovery and duplicate work against the existing baseline before changing retry ownership. |
| Provider selection | Explicit partitions, reservations and direct HTTP | Evaluate GPU Router-style expiry estimates for approved work and optional LiteLLM transport separately. Keep free allowances, expiring subscriptions and metered charges distinct. |
| Quality | Local exact checks and isolated HTTP tests | Consider quota-aware judge model selection from `LLMS_AVAILABLE` (staying strictly within daily/monthly benchmark caps). Never route general IDE traffic through the judge. |

Keep interactive work ahead of approved background tasks. When useful work ends, release finite managed sessions. A future inactivity timer, automatic provisioning, paid API fallback and a v2.1 release remain separate decisions.
