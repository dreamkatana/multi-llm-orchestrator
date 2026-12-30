# Gemini and Antigravity · project handoff

Work on `v2.0-local-routing`. Reply to João in European Portuguese. Keep files, code, comments and commits in English. Read [AGENTS.md](AGENTS.md) for invariants and [PLAN.md](PLAN.md) for priorities. [TODO.md](TODO.md) tracks remaining work. On João's machine, read `.runs/advance/HANDOFF.md` for the private job references and recovery steps. The agents share files, not a live conversation.

## When João asks you to continue

1. Check `git status -sb` and preserve the uncommitted changes. Coordinate a single writer and a single collector. Check the existing Kaggle job first. A local collector stopping does not cancel a queued kernel. Never submit a replacement.
2. While the existing job waits, work on the **v2 Actions report** if authorized. Its source is [metrics_page.py](metrics_page.py) and its generated artifact is `build/metrics.html`. Preserve the historical v1 page `docs/index.html`, its JSON files and the original benchmark inputs.
3. Use the existing Colab measurements. Keep unverified Kaggle performance out of comparisons. Follow the [decision sequence](PLAN.md#next-session) for collection, checks and reporting. Record each step in TODO.md and the private handoff. Keep account details, paths to credentials, raw prompts and answers out of Git.

The project MCP is `multi-llm-orchestrator`. Use `local_status` for passive checks and `local_infer` for approved independent text tasks. The legacy global `local-ai-worker` can swap out the selected models. Leave it untouched. Conserve planner tokens by reading only relevant files and reporting concise changes.

This handoff prioritizes **expiry-aware full utilization** across local GPU, local NPU, Colab CU and Kaggle GPU-h (only credentials and `.env` stay strictly local). It grants no permission to publish, merge or implement v2.1.
