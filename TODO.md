# Lista de trabalho

## Fase 1

- [x] Branch v2.0 e versão 2.0.0-alpha.1.
- [x] Registo de endpoints e redistribuição por falha em LangGraph e batch.
- [x] Persistência incremental e execução em segundo plano de lotes JSON.
- [x] Preparação local de scripts para Kaggle e Colab, sem túnel público.
- [x] Seis testes locais com falha HTTP, timeout tardio, retoma, processo separado, preparação Kaggle e limpeza Colab simulada.

## Fase 2 · próxima sessão

- [ ] Implementar acompanhamento Kaggle em cloud.py com cliente injetável, persistência de slug e versão, polling limitado com backoff e recolha em diretório isolado. Testar primeiro sem rede.
- [ ] Validar resultados e combinar IDs remotos com o manifesto local sem sobrescrever respostas já aceites. Testar resposta parcial e repetida.
- [ ] Adicionar verificação de quotas antes da submissão, limites de espera e recuperação após encerramento do controlador. Confirmar estado após falha do comando de criação.
- [ ] Testar no computador do João o arranque dos dois servidores locais e a queda controlada de um endpoint de teste. Medir comportamento com as configurações reais.
- [ ] Confirmar CLIs, autenticação, permissões e hardware. Usar um pequeno lote sintético em cada fornecedor e verificar a libertação das sessões. Nunca incluir credenciais no relatório.

## Fases seguintes

- [ ] Isolar o teste funcional HTTP e distinguir validação sintática de sucesso funcional no relatório.
- [ ] Redis Streams opcional, registo de saúde, limites de concorrência e retoma automática do serviço local.
- [ ] Kaggle Benchmarks com orçamento e resultados de qualidade. Ver CLOUD_PROVIDERS.md.
- [ ] Migrar bench_matrix.py e worker_pool_demo.py para o registo comum preservando a referência v1.
- [ ] Atualizar dashboard com resultados reais, executar matriz de falhas e rever diff antes de merge.
