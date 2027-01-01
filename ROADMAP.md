# Roadmap

The current development phase closes with the first real project use. [PLAN.md](PLAN.md) describes the operating policy and [the validation report](docs/validation.md) records measured behavior.

## Optional improvements after real use

| Improvement | Evidence needed |
|---|---|
| Better selection for mixed coding and reasoning tasks | Comparable grounded cases on GPU, Groq and NVIDIA with acceptance and latency measured |
| Additional free providers | An official programmatic endpoint and a repeatable small quality check |
| Redis Streams | Several persistent consumers with a verified need beyond the local SQLite queue |
| Long-running user-managed sessions | A demonstrated need for an inactivity policy and reliable provider lifecycle controls |

Reusable ideas include provider state and reconciliation from [gpu-router](https://github.com/ayushg8/gpu-router), health and capacity scoring from [SOLLOL](https://github.com/B-A-M-N/SOLLOL), optional transport from [LiteLLM](https://docs.litellm.ai/docs/router/learn/concepts), provider integration from [OmniRoute](https://github.com/cheaper-inference/OmniRoute) and checkpoints from [LangGraph](https://docs.langchain.com/oss/python/langgraph/persistence). Keep the existing scheduler as the owner of task retries. Quota and cost decisions remain manual.

## Next measurement

Compare a matched public development task under standard and distributed Kilo coordination. Measure accepted patches, coordinator tokens, elapsed time and idle intervals. Evaluate multi-host consumers only after measuring contention in the shared SQLite controller.
