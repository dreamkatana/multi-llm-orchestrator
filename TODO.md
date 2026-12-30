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
- [ ] Agree on capacity limits, memory-pressure thresholds and remote shutdown controls before extending the queue.

## Fase 2 · trabalho futuro, fora da validação atual

- [ ] Implementar acompanhamento Kaggle em cloud.py com cliente injetável, persistência de slug e versão, polling limitado com backoff e recolha em diretório isolado. Testar primeiro sem rede.
- [ ] Validar resultados e combinar IDs remotos com o manifesto local sem sobrescrever respostas já aceites. Testar resposta parcial e repetida.
- [ ] Adicionar verificação de quotas antes da submissão, limites de espera e recuperação após encerramento do controlador. Confirmar estado após falha do comando de criação.
- [ ] Confirmar CLIs, autenticação, permissões e hardware. Usar um pequeno lote sintético em cada fornecedor e verificar a libertação das sessões. Nunca incluir credenciais no relatório.

## Fases seguintes

- [ ] Isolar o teste funcional HTTP e distinguir validação sintática de sucesso funcional no relatório.
- [ ] Redis Streams opcional, registo de saúde, limites de concorrência e retoma automática do serviço local.
- [ ] Kaggle Benchmarks com orçamento e resultados de qualidade. Ver CLOUD_PROVIDERS.md.
- [ ] Migrar bench_matrix.py e worker_pool_demo.py para o registo comum preservando a referência v1.
- [ ] Atualizar dashboard com resultados reais, executar matriz de falhas e rever diff antes de merge.
