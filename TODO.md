# Release checklist

- [x] Start the configured GPU launcher and OmniRoute together and preserve existing services on exit.

- [x] Diagnose the Kilo Code compaction loop and verify both local MCP workers independently.
- [x] Verify Kilo Code mode via the extension CLI with OmniRoute and both MCP workers.
- [x] Return per-task latency and token metrics in MCP inference responses and expose `fleet_infer`, `colab_infer` (persistent warm session with 12-hour inactivity watchdog), `hybrid_infer` (direct sync-wait), `job_status` and `job_stop`.

- [x] Preserve the v1 benchmark and dashboard as historical references.
- [x] Validate the local queue, endpoint fallback, editor protocols and cloud cleanup.
- [x] Configure the seven OmniRoute combos and verify a local and gateway fleet.
- [x] Obtain real Colab and Kaggle measurements and verify the full hybrid batch.
- [x] Organize tests, scripts, contributor documentation and the Pages entry point.
- [x] Record the README review, including the stopped Kaggle collector, and verify the published Pages site.

Quotas and costs are managed manually in this version. Optional longer-term enhancements are documented in [ROADMAP.md](ROADMAP.md).

## Distributed goals

- [x] Add shared MCP scheduling, warm Colab admission, cancellation, recovery, a reusable skill and client event accounting.
- [x] Check Kilo CLI delegation and separate warm Colab reuse with synthetic prompts.
- [ ] Measure a comparable development workload and late Colab admission on real concurrent work. Reconcile the tool count in the pending README changes before publication.

- [x] Keep an existing A100 or release the managed session before requesting one from the service launcher.
- [x] Give the warm A100 request a bounded acquisition timeout and identify the timed out provider command.
- [x] Document editor delegation, Git checkpoints and landing-page metadata.
- [x] Make Colab preparation opt-in when launching local services.
