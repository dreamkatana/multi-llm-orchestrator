# Work list

## Pause and handoff · 2026-12-30 08:19 UTC

- [x] Stop local collection at João's request. Colab has zero active assignments. Preserve the pending Kaggle reservation.
- [x] On resumption, checked the existing private Kaggle job (`cloud-k2`), collected all 5/5 responses, verified 2×T4 + `qwen3.6:35b` residency (`22.5 GB` VRAM), scored 4/5 in isolated sandbox (`68.87 tok/s` warm, `0.16` GPU-h consumed) and closed the reservation (`active: 0`).
- [x] Test the T4 capacity profile with Qwen3 14B. Five responses, four accepted including the isolated HTTP check. The scheduling case failed.
- [x] Verify the graph CLI, native SQLite checkpoints, mid-node recovery and Bubblewrap HTTP checks. All 78 offline tests passed with optional dependencies.
- [x] Add [Gemini handoff instructions](GEMINI.md) and the [next-session sequence](PLAN.md#next-session).
- [x] Update the v2 Actions report via `metrics_page.py` and reviewed aggregates (`benchmarks/v2/cloud_summary.csv` -> `build/metrics.html`) with both Colab 1×T4 and Kaggle 2×T4 verified results. Preserved `docs/index.html` and the v1 JSON archive.
- [x] Review the uncommitted changes and document checkpoint (`langgraph_pool.py` `--run-dir`/`--resume`/`--functional`) and capacity options (`cloud.py` `--profile capacity`/`--colab-gpu`) before release. Left live judge calibration paused.
- [x] Update the private handoff and this checklist after each authorized step.

## Fase 1

- [x] Branch v2.0 e versão 2.0.0-alpha.1.
- [x] Registo de endpoints e redistribuição por falha em LangGraph e batch.
- [x] Persistência incremental e execução em segundo plano de lotes JSON.
- [x] Preparação local de scripts para Kaggle e Colab, sem túnel público.
- [x] Seis testes locais com falha HTTP, timeout tardio, retoma, processo separado, preparação Kaggle e limpeza Colab simulada.
- [x] Plano, quatro manifestos, gabarito, modelo CSV e simulação disponíveis em [benchmarks/v2](benchmarks/v2/).

## Local validation and next decisions

- [x] Run six offline tests and verify both devices with q3.
- [x] Warm up each device and finish 45 foreground batches across q12, q30 and q30-320. Score against the reference answers.
- [x] Check background completion and unchanged persisted results after resume. Test endpoint failures with simulated servers.
- [x] Report 38 completed legacy workload comparisons. The user stopped the campaign before the 320-token comparison.
- [x] Screen Qwen2.5-Coder 7B against local baselines. See [PLAN.md](PLAN.md).
- [x] Add local task routing to batch and LangGraph. Keep the Coder model excluded. Validate with simulated workers.
- [x] Record per-attempt tokens, latency, failures and optional rate-based estimates. Add an Actions CPU probe and HTML report.
- [x] Add an optional LiteLLM transport with a single retry owner, classify endpoint failures and compare a local NPU sample.
- [ ] Reconcile estimated and billed costs before reporting savings.
- [x] Add an opt-in SQLite queue for approved local manifests, with priorities, deduplication, watch mode and crash recovery.
- [x] Enforce one in-flight request per local origin, prioritize interactive waiters and defer low-priority jobs under memory pressure.
- [x] Add an authenticated local editor bridge and optional MCP tools. Verify SDK transports with fake servers, then verify q3 against real AMD endpoints.
- [x] Connect the project MCP to the installed Antigravity CLI, verify a real status call and preserve the prior global integration.
- [x] Confirm an interactive tool-call round trip on both selected local models (`Qwen3.5 9B` GPU `3.528 s`, `qwen3.5-4b-FLM` NPU `2.228 s`, both returned valid `tool_calls`).
- [ ] Calibrate the provisional RAM and PSI thresholds during normal interactive use.

## Finite cloud jobs

- [x] Add an injectable official CLI adapter, persisted intent, bounded polling, private collection, versioned references and resumption without blind resubmission.
- [x] Validate receipts, reject unexpected IDs, preserve completed results and selectively retry synthetic benchmark misses locally.
- [x] Test ambiguous submission, rate limits, interrupted execution, insufficient quota, failed cleanup, malformed results and both GPU layout decisions offline.
- [x] Verify a real Colab T4 round trip and check that no assignment remains.
- [x] Add conservative per-provider reservations, one-time reconciliation, advisory estimates and a fixed synthetic Kaggle Benchmarks calibration with offline tests.
- [x] Run explicit local, Colab and Kaggle partitions concurrently in simulations. Test lost acknowledgments, private IDs, restart and selective recovery.
- [x] Confirm a live hybrid batch (`hybrid-live-1`: local `gpu`+`npu` + Colab `1xT4` `qwen3:14b`, `4/4` complete, `cleanup: released`, `3/4` exact match — `local_a`/`colab_a`/`colab_b` ok, `local_b` npu miss, `0.07` CU consumed).
- [x] Confirm the live judge calibration on the fixed synthetic `q3` benchmark (`google/gemini-3.1-flash-lite-preview`, `agree: 3/3`, `$0.05` local ceiling, `< $0.01` billed). Keep general IDE traffic out of the judge.
- [x] Install the Kaggle CLI for the current user, authenticate, read both quota pools and submit a private notebook.
- [x] Confirm Kaggle accelerator allocation (`2x Tesla T4`, `qwen3.6:35b` resident across `11869+11105 MiB` VRAM) and final state (`complete`, `cleanup: terminal`, `pending: 0`).
- [x] Add `setup_omniroute.sh`, start OmniRoute v3.8.56 (`:20128`), register `local-npu`, `local-gpu`, `orchestrator` (`:8765`) and `codex` inside `~/.omniroute/` (zero-fork), and verify `WORKERS=groq,omni,npu` `q12` (`12/12` strict in `4.7 s`). Excluded Lightning AI, GitHub Models (retired Jul 2026), Mistral direct API (`402`) and Cerebras.
- [x] Add an opt-in `--allow-pool` flag to `hybrid.py` and upstream-prefix slot isolation on OmniRoute (`:20128`) in `capacity.py` (`80/80` offline tests passing). Verified live 30-task full-fleet run (`hybrid-fleet-q30`) across **all 7 backends simultaneously** (`groq` 11/11, `codex` 4/4, `colab 1xT4` 4/4, `kaggle 2xT4 qwen3.6:35b` 4/4, `local-gpu 9B` 2/2, `local-npu 4B` 2/3, `gemini-3.8-flash` 0/2 -> **`27/30` strict**, `0` pending, `active_reservations: []`).

## Fases seguintes

- [ ] Redis Streams opcional, registo de saúde, limites de concorrência e retoma automática do serviço local.
- [ ] Migrar bench_matrix.py e worker_pool_demo.py para o registo comum preservando a referência v1.
- [ ] Atualizar dashboard com resultados reais, executar matriz de falhas e rever diff antes de merge.
