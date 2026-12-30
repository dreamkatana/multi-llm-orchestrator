# Contributing

Open an [issue](https://github.com/dreamkatana/multi-llm-orchestrator/issues) with the workflow, expected result and a small reproduction. Mention the worker type and model when they affect the issue. Redact URLs with credentials, prompts, account details and private results.

Use a branch from `main` and keep the change focused. Write repository material in English. Install `requirements.txt` and run `python -m unittest -v` from the root. The automated suite uses offline fixtures and local mock endpoints. Features with optional dependencies also use `requirements-optional.txt`. Add regressions under `tests/` where the existing suite misses the behavior.

## Where to start

| Change | Files |
|---|---|
| Batch dispatch, retries and routing | `batch.py`, `resilient_pool.py`, `routing.py` |
| Provider lifecycle and receipts | `cloud.py`, `hybrid.py`, `cloud_runtime.py`, `colab_session.py` |
| Editor HTTP bridge and MCP tools | `ide_mcp.py`, `ide_server.py`, `ide_chat.py` |
| Content checks and isolated API validation | `quality.py`, `functional.py` |
| Gateway policy and reporting | `fleet.py`, `metrics_page.py`, `benchmarks/v2/` |
| Setup and documentation | `scripts/`, `docs/guides/`, `README.md` |

Root command modules retain their existing paths for shell scripts, editor configurations and automated tools. Keep synthetic inputs and reviewed aggregate results in `benchmarks/`. Keep run state and secrets in ignored private directories. Submit evidence showing whether the result came from a simulation or real hardware. Test cloud failure handling without submitting live jobs. If you measured a provider, report quality and end-to-end time with the accelerator and model.

For documentation changes, verify the commands from a new virtual environment and check links. The Pages entry point is `docs/index.html`. Preserve the historical snapshot in `docs/v1.html`.
