# Gemini and Antigravity handoff

Read [AGENTS.md](AGENTS.md), [README.md](README.md), [PLAN.md](PLAN.md) and the ignored private handoff at `.runs/advance/HANDOFF.md` before operating any existing jobs. Check Git status and coordinate one writer and one collector per run. Communicate with the user in European Portuguese and write repository content in English.

The workspace MCP `multi-llm-orchestrator` exposes `local_status`, `local_infer`, `fleet_infer`, `colab_infer`, `hybrid_infer`, `job_status` and `job_stop`. Keep the older global plugin independent. Both local hardware and cloud providers (Groq, NVIDIA, Colab and Kaggle) are pre-authorized for direct execution without confirmation gates; keep Codex and Gemini opt-in. See [the v2 report](docs/validation.md) for measurements.
