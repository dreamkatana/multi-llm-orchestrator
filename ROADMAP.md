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

## Reutilização antes de implementar

Comparação documental de 29 de dezembro de 2026. Não foram instalados nem testados estes projetos adicionais.

| Projeto | Aplicação ao plano | Decisão proposta |
|---|---|---|
| [gpu-router](https://github.com/ayushg8/gpu-router) | Quotas, seleção de Kaggle ou Colab, transferência de checkpoints | Conceito reutilizado em `cloud.py` / `quota_ledger.py` (Linux-nativo). Lightning AI testado ao vivo e excluído por não oferecer créditos gratuitos de GPU (`insufficient balance`). |
| [OmniRoute](https://github.com/cheaper-inference/OmniRoute) | Gateway local OpenAI-compatible para 500+ provedores e free-tiers (Groq, Cerebras, OpenRouter `:free`) | Helper opcional em `setup_omniroute.sh` (`:20128`) + templates no `.env.example` para ligar como worker extra no `resilient_pool.py`. |
| [LangGraph persistence](https://docs.langchain.com/oss/python/langgraph/persistence) | Retoma do grafo por thread_id | Experimentar SqliteSaver local antes de introduzir mais infraestrutura. Para granularidade por artefacto, separar tarefas ou manter os registos por ID. |
| [LiteLLM Router](https://docs.litellm.ai/docs/router/learn/concepts) | Balanceamento, cooldown e fallback de endpoints compatíveis | Avaliar como adaptador. Escolher uma única camada responsável pelos retries e medir tentativas reais. Não substituir o controlo de jobs remotos por um proxy HTTP. |
| [SOLLOL](https://github.com/B-A-M-N/SOLLOL) | Escolha de instância Ollama por disponibilidade e VRAM | Estudar os critérios de encaminhamento. Verificar separadamente llama-server e Lemonade. |
| [Ray](https://docs.ray.io/en/latest/core/fault-tolerance/tasks.html) | Reexecução de tarefas após perda de processos ou nós | Reavaliar apenas quando existirem vários nós persistentes sob controlo próprio. |

Teste de decisão para a fase 2: comparar o coordenador atual com um adaptador pequeno usando os mesmos prompts sintéticos e falhas injetadas. Medir tarefas perdidas, pedidos repetidos, tempo de recuperação, latência e dependências. Exigir zero perdas de resultados persistidos. Não adicionar bibliotecas só por sobreposição funcional.
