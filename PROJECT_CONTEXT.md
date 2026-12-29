# Contexto de continuidade · 29 de dezembro de 2026

João quer combinar a máquina local com sessões efémeras do Colab Pro e Kaggle, reduzir a intervenção no browser e comparar o desempenho com a v1. A GPU local já caiu por falta de memória. A prioridade é terminar o trabalho com os recursos restantes, mesmo quando um pedido já saiu da fila. A conversa passa para o Codex CLI através destes documentos. Não depender do histórico do chat.

## Ponto de partida

- Repositório dreamkatana/multi-llm-orchestrator, main em 7681dcd306dd3b4cf44f1050e752fff81951d37d. O GitHub permite comparar main...v2.0. A comparação do ponto inicial permanece possível pelo SHA mesmo que main avance.
- A v1 usava LangGraph, três deques e Redis opcional para estado. O planner preferia Colab, o frontend usava a GPU AMD Radeon 860M via Vulkan e a NPU AMD XDNA 2 usava FastFlowLM via Lemonade. A falha podia resultar num ficheiro vazio. O executor era fixo em três threads.
- O README original regista 41,44 s contra 140,29 s em 12 tarefas, 3,39× de aceleração e pico de 48,68 tokens/s em 30 tarefas. A GPU ficou mais estável com contexto 4K e zram zstd. São resultados históricos, sem reprodução nesta alpha.
- Referências locais: llama-server Qwen3.5 9B na porta 8088 e Lemonade Qwen3.5 4B na porta 13305. O modelo remoto variava entre Qwen3 14B e 32B. O exemplo de LangGraph continua especializado numa API de saúde, HTML e KPIs. O lote de 20 projetos continua sequencial entre projetos.

## Script original fornecido no chat

colab_kaggle_cloud_gpu.py estava no .gitignore. Instalava Ollama e cloudflared, somava VRAM, escolhia Qwen3 14B com 32K abaixo de 36 GiB e 32B com 32K ou 64K acima desse limiar. Ativava Flash Attention, cache q8_0 e um pedido simultâneo. Publicava a porta 11434 inteira sem autenticação e imprimia uma URL base para Cline. O orquestrador usa a rota completa /v1/chat/completions, sem streaming.

O comentário indicava 15 minutos, o limite real era 3600 segundos. O watchdog observava utilização a cada 30 segundos e só terminava o túnel. A v2 reutiliza a ideia de Ollama por sessão, observa memória livre por dispositivo e termina os processos. O código original privado continua ignorado. O contexto técnico foi preservado sem dados pessoais desnecessários ou credenciais.

## Decisões e dúvidas

O modo local é prioritário. Os lotes cloud são finitos e opcionais. Comparar duas T4 independentes com um 32B distribuído. Avaliar o custo do arranque antes de enviar tarefas curtas. Reservar o Model Proxy à avaliação de benchmarks. Confirmar modelos, permissões e quotas na conta. Não houve autenticação cloud nem benchmark em GPU real durante a criação da alpha.
