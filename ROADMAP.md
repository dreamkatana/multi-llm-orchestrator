# Plano da versão 2.0

## Fase 1 · Alpha local entregue

Registo configurável, escalonamento com preferência e roubo de trabalho, fallback, lotes retomáveis, processo separado do terminal, integração no LangGraph e geração de jobs privados. Critério de aceitação local cumprido com servidores simulados. Ainda falta validar hardware real.

## Fase 2 · Fechar o ciclo dos jobs cloud

Criar adaptadores para submissão, estado, recolha, cancelamento quando suportado e reconciliação. Persistir o identificador antes de repetir qualquer operação. Validar o esquema dos resultados, rejeitar IDs desconhecidos e reenviar só os pendentes localmente. Simular timeout, resposta 429, indisponibilidade, falha de autenticação, falta de memória e perda da VM. Confirmar que não há novo push após uma resposta ambígua. Medir a primeira execução real com dados sintéticos e saldo confirmado.

## Fase 3 · Filas duráveis e controlo de capacidade

Migrar de JSON por lote para Redis Streams opcional com grupos de consumidores, leases, recuperação e limites por endpoint. Preservar modo local sem Redis. Adicionar circuit breaker com cooldown, estado por worker e concorrência global por GPU. Comparar estimativa local com espera, upload, download, arranque e inferência cloud. Experimentar até 5 tarefas locais, Colab para tarefas complexas, Kaggle a partir de 15 independentes e ambos a partir de 30. São hipóteses para medição. Não ativar instâncias ociosas por calendário.

## Fase 4 · Qualidade e segurança

Restaurar o teste funcional do backend em isolamento sem segredos, com limites de memória, rede e tempo. Integrar kaggle_judge apenas nos benchmarks elegíveis com controlo diário e mensal. Avaliar qualidade de forma reproduzível e continuar a entregar resultados locais se o avaliador falhar.

## Fase 5 · Comparação e release

Executar as mesmas tarefas e limites de tokens da v1. Comparar GPU local, GPU + NPU, Colab, duas T4 com modelos independentes e 32B distribuído. Medir arranque frio e quente, p50/p95, tokens/s, duração total, custo por tarefa válida, retries e sucesso. Preservar dados históricos e separar resultados simulados. Testar cache de pesos privados respeitando licenças. Adiar TPU até existir backend compatível.

Considerar 2.0 estável quando os testes reais de falha, retoma, isolamento, quotas e encerramento passarem, o painel distinguir rapidez de qualidade e a comparação com main estiver revista. A criação da branch não publica uma release nem faz merge.
