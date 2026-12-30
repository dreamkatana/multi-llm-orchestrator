# Lista de trabalho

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
- [ ] Confirm an interactive editor session and tool support for each selected model before using generated tool calls.
- [ ] Calibrate the provisional RAM and PSI thresholds during normal interactive use.

## Finite cloud jobs

- [x] Add an injectable official CLI adapter, persisted intent, bounded polling, private collection, versioned references and resumption without blind resubmission.
- [x] Validate receipts, reject unexpected IDs, preserve completed results and selectively retry synthetic benchmark misses locally.
- [x] Test ambiguous submission, rate limits, interrupted execution, insufficient quota, failed cleanup, malformed results and both GPU layout decisions offline.
- [x] Verify a real Colab T4 round trip and check that no assignment remains.
- [x] Add conservative per-provider reservations, one-time reconciliation, advisory estimates and a fixed synthetic Kaggle Benchmarks calibration with offline tests.
- [x] Run explicit local, Colab and Kaggle partitions concurrently in simulations. Test lost acknowledgments, private IDs, restart and selective recovery.
- [ ] Confirm a live hybrid batch after matching the remote startup cost and quality to an eligible workload.
- [ ] Confirm the benchmark proxy URL, eligibility and actual billing on an authenticated account before relying on live judge scores.
- [ ] Authenticate the Kaggle CLI locally and confirm a private notebook run, actual accelerator allocation and final state. Do not count simulations as provider results.

## Fases seguintes

- [ ] Isolar o teste funcional HTTP e distinguir validação sintática de sucesso funcional no relatório.
- [ ] Redis Streams opcional, registo de saúde, limites de concorrência e retoma automática do serviço local.
- [ ] Migrar bench_matrix.py e worker_pool_demo.py para o registo comum preservando a referência v1.
- [ ] Atualizar dashboard com resultados reais, executar matriz de falhas e rever diff antes de merge.
