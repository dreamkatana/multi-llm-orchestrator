# Lista de trabalho

## Fase 1

- [x] Branch v2.0 e versão 2.0.0-alpha.1.
- [x] Registo de endpoints e redistribuição por falha em LangGraph e batch.
- [x] Persistência incremental e execução em segundo plano de lotes JSON.
- [x] Preparação local de scripts para Kaggle e Colab, sem túnel público.
- [x] Seis testes locais com falha HTTP, timeout tardio, retoma, processo separado, preparação Kaggle e limpeza Colab simulada.
- [x] Plano, quatro manifestos, gabarito, modelo CSV e simulação disponíveis em [benchmarks/v2](benchmarks/v2/).

## Próxima sessão · validar a v2.0 localmente

Seguir a secção 4 do [plano de benchmark](benchmarks/v2/Plano_Benchmark_LLM_v2.md). Assinalar apenas medições efetivamente realizadas no computador do João.

- [ ] Registar commit, Python, versões dos servidores, modelos, quantização, contexto, memória e modo de energia. Correr `python -m unittest -v`.
- [ ] Verificar os endpoints locais e executar `q3.json` com GPU + NPU. Confirmar os IDs e os dispositivos que participaram.
- [ ] Fazer aquecimento individual. Medir `q12.json` em GPU, NPU e ambas. Separar sessões frias das quentes.
- [ ] Completar a matriz com `q30.json` e `q30-320.json`, cinco repetições por combinação no total. Usar diretórios novos em `.runs/` e manter os manifestos originais.
- [ ] Validar a execução em segundo plano, a retoma sem repetição de sucessos e a falha controlada de um endpoint de teste. Não provocar OOM real.
- [ ] Gerar `resumo.csv` pelo procedimento do plano. Comparar acertos, pendentes e mediana de tarefas corretas por minuto. Registar limitações e anomalias para discussão.
- [ ] Apresentar os resultados ao João antes de qualquer alteração funcional. A v2.1 fica pendente de novo pedido.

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
