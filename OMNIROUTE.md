# OmniRoute and the reviewed fleet

The gateway exposes explicit models and interactive combos. The Python coordinator distributes independent tasks, enforces local capacity and preserves results. Colab and Kaggle continue to run finite, separate job partitions. The HTTP editor bridge remains local-only, while the workspace MCP exposes `fleet_infer` for the reviewed local and free pool alongside explicit `hybrid_infer` job controls.
Install the optional gateway with `bash scripts/setup_omniroute.sh` after installing Node.js and npm. The helper uses a user-local npm prefix. Configure a loopback listener and keep gateway credentials private.

| Combo | Targets in order |
|---|---|
| free-fast | Groq Qwen 3.8 27B, Groq GPT-OSS 120B |
| free-reasoning | NVIDIA Nemotron Ultra, Groq GPT-OSS 120B |
| free-coding | Groq GPT-OSS 120B, NVIDIA Nemotron Ultra |
| long-context | NVIDIA Nemotron Ultra, Gemini Flash |
| local-only | AMD GPU, AMD NPU |
| premium | Codex, Gemini Flash |
| background | AMD NPU, AMD GPU, Groq Qwen 3.8 27B, NVIDIA Nemotron Ultra |

Select long-context or premium explicitly when Gemini or Codex usage is approved. The fleet scheduler uses direct model IDs so the coordinator retains control of fallback. It excludes gateway auto aliases and the orchestrator bridge from outgoing calls.

```sh
python fleet.py inventory
python fleet.py quota --include-cloud
python fleet.py combos
python batch.py .runs/reviewed --tasks benchmarks/v2/q3.json --fleet
python quality.py .runs/reviewed q3
```

The catalog lists advertised pricing and capabilities. Listed zero-priced rates do not verify account billing or availability. Missing rates remain unknown. `fleet.py combos --apply` creates missing named combos and preserves existing definitions. Use `--fleet` (or MCP `fleet_infer`) to dispatch across the reviewed local and free gateway pool. The batch keeps its fleet setting when resumed. Add `--fleet` to `hybrid.py prepare` (enabled by default in MCP `hybrid_infer`) to use the same policy alongside Colab and Kaggle partitions. Both modes fall back to local workers when the catalog cannot be reached.

The fleet ranks known expiring headroom, local placement and reviewed accuracy. Preferences are soft and arithmetic eligibility excludes the NPU. Quota totals and reset timestamps are read separately. Exhausted gateway allowances exclude that provider when the gateway reports a numeric remaining percentage. Unknown balances carry no expiry priority. Gemini and Codex are excluded from the automatic fleet. Colab and Kaggle capacity is advisory until an explicit job is submitted. The browser gateway handles account-side limits.

NVIDIA Ultra and Bilibili translation passed one synthetic case each. AI Horde returned 404 for the available Apertus model. NVIDIA Lightning returned no usable text after reaching the output budget. Cloudflare Playground and Duck.ai use browser-facing integrations in the installed gateway. Keep them out of unattended routing. The official Cloudflare Workers AI API is a separate option. OpenRouter free targets remain pending because the gateway catalog exposed no explicit free variants. No model is eligible solely because it appears in the catalog.

Run `python metrics_page.py` for the v2 report. It reads reviewed aggregates. Private logs and quota snapshots stay in `.runs/`. Provider-reported tokens exclude unreported usage. Correctness on the synthetic cases does not establish accuracy for larger work.
