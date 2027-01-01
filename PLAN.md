# Current plan

For Kilo Code, use a tool-capable coordinator with enough space for the editor instructions and tool schemas (such as `omniroute/free-coding`). Delegate tasks directly through the workspace MCP (`fleet_infer` as the high-speed default across Groq, NVIDIA and local GPU/NPU; `colab_infer` for persistent warm Colab GPU sessions with a 12-hour inactivity watchdog; `hybrid_infer` for distributed batches including Colab and Kaggle; and `local_infer` when targeting local hardware directly). See [editor validation](docs/validation.md#kilo-code).

Use the v2 implementation in real projects without local-only restrictions or per-task cloud confirmation prompts. See [the operating guide](docs/guides/operations.md), [OmniRoute policy](OMNIROUTE.md) and [validation report](docs/validation.md). Machine-specific history stays in the ignored `.runs/advance/HANDOFF.md`.

- Prefer the reviewed free gateway fleet (`groq`, `nvidia`) alongside the AMD GPU for code and arithmetic and the NPU for fast structured work. The CPU coordinates work and verifies outputs.
- Keep Codex and Gemini out of automatic fleet selection so paid coding subscriptions remain conserved unless explicitly selected.
- Start warm Colab sessions (`colab_infer`) or finite cloud/hybrid jobs (`hybrid_infer`) immediately when requested. Reconcile existing jobs by their recorded IDs and collect the actual results.
- Existing per-job time limits, the 12-hour Colab inactivity watchdog, and conservative ledger reservation checks protect provider balances automatically.
- Use short verification runs for changes. Preserve v1 results, original v2 manifests and private state. Record implementation and measurement evidence in the repository guides and private handoff as appropriate.

The [roadmap](ROADMAP.md) records optional improvements that can be assessed after real use.

## Distributed development

Use orchestrate_goal for dynamic work across projects. Start with a stable ID and compact independent tasks, then inspect controller and client events before reporting participation. See [operations](docs/guides/operations.md#distributed-development).
