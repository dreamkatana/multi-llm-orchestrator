# Current plan

For Kilo Code, use a tool-capable coordinator with enough space for the editor instructions and tool schemas (such as `omniroute/free-coding`). Delegate independent tasks through the workspace MCP (`local_infer` for private local work, `fleet_infer` for approved local + free gateway work, and two-step `hybrid_infer` / `job_status` / `job_stop` for explicitly approved Colab and Kaggle partitions). See [editor validation](docs/validation.md#kilo-code).

Use the v2 implementation in real projects. See [the operating guide](docs/guides/operations.md), [OmniRoute policy](OMNIROUTE.md) and [validation report](docs/validation.md). Machine-specific history stays in the ignored `.runs/advance/HANDOFF.md`.

- Prefer the AMD GPU for code and arithmetic and the NPU for simple structured work. The CPU coordinates work and verifies outputs.
- Use the local editor integrations or an explicitly approved gateway fleet. Keep Codex and Gemini out of automatic fleet selection.
- Submit finite cloud jobs when the input is approved for the selected providers. Reconcile existing jobs by their recorded IDs and collect the actual results.
- Manage quotas and costs manually. Existing per-job time limits and conservative reservation checks remain available.
- Use short verification runs for changes. Preserve v1 results, original v2 manifests and private state. Record implementation and measurement evidence in the repository guides and private handoff as appropriate.

The [roadmap](ROADMAP.md) records optional improvements that can be assessed after real use.
