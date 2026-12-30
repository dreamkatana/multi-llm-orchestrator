# Antigravity and Codex handoff · 2026-12-30

Paused at 08:19 UTC. The supervised Colab T4 run used Qwen3 14B in GPU memory. The five-case run took 435.92 s including setup, with three exact JSON matches, one incorrect scheduling answer and an API that passed isolated HTTP validation. Warm generation was 17.77 tokens/s across the final four requests. No Colab session remains. The private Kaggle job was still queued and local polling stopped. The latest status and Gemini conversation reference are in the private handoff.

See [PLAN.md](PLAN.md) for current decisions. The private local handoff under `.runs/advance/` tracks live job state separately from public documentation. Query the actual CLI before performing any lifecycle action.

- The new workspace MCP exposes `local_status` and `local_infer`. The real Antigravity CLI successfully invoked the status tool. The older global plugin selects different models. Keep it independent of this project's routing.
- The GPU-only launcher reproduces the local Vulkan settings at 4K with reasoning off. The legacy full-stack shell script can change the NPU model. The real system service is `lemond.service`. A status response describes the configured models and passive health, not proof of an active inference server.
- Local direct HTTP and LiteLLM both scored 3/3 on the NPU. The single samples took 3.60 and 5.84 seconds, including SDK initialization. Keep direct HTTP as the default. The real local editor transports scored 3/3 across the HTTP client and MCP SDK.
- A CUDA probe on Colab T4 with Qwen2.5 1.5B returned three responses, one correct after formatting cleanup. Selective GPU repair reached 3/3. Short cold Ollama runs reached inference without saved answers. Always distinguish startup, completed responses and accepted answers. See [cloud operations](CLOUD_PROVIDERS.md).

## Local benchmark · 2026-12-29

Use [PLAN.md](PLAN.md) for current priorities. The earlier notes below describe the starting point. Branch v2.0 at 5a4850f preserves the Python reference from 71d29aac. Keep private logs under the ignored `.runs/benchmark/` directory.

- Local JSON matrix, 45 batches and 1,080 tasks. GPU and combined modes each scored 360/360. NPU alone scored 299/360. All 61 errors were incorrect totals. The combined q30 median was 34.49 seconds. The GPU used a 4096-token context with reasoning disabled. Lemonade served Qwen3.5 4B on the NPU.
- Legacy workloads, 38 completed batches and 780 responses. With both devices and 30 tasks at 160 tokens, median time was 144.41 s on main and 123.05 s on v2 across four runs each. Output lengths differed. Checks were structural. The user stopped the campaign. Do not combine these figures with the JSON matrix.
- Short v2 screen, one batch per model. The JSON cases were q01, q02, q06, q12 and q15. Three small Python functions were checked by syntax tree equality without execution. Scores are specific to these cases.

| Model | Backend | Data / 2 | Arithmetic / 3 | Python / 3 | Batch seconds |
|---|---|---:|---:|---:|---:|
| Qwen3.5 9B | Vulkan | 2 | 3 | 3 | 12.76 |
| Qwen3.5 4B | FLM | 2 | 0 | 3 | 10.41 |
| Qwen2.5-Coder 7B | Ollama | 2 | 0 | 3 | 28.09 |
| Phi-4 Mini 4B | FLM | 1 | 0 | 3 | 11.89 |

Ollama started cold and reported the Coder weights in GPU memory. Its first response took 18.3 s including loading. Other servers were already loaded before timing. These durations cannot rank steady-state speed. No requests were pending. No remote inference was used.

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

- **Estratégia atualizada (30 de dezembro de 2026):** aproveitamento total orientado à renovação (*expiry-aware*) de todos os recursos disponíveis (GPU local `Qwen3.5 9B`, NPU local `Qwen3.5 4B`, quotas semanais/mensais de Kaggle `2×T4` e Colab `T4`, e free-tiers instantâneos via **OmniRoute** em `127.0.0.1:20128/v1`). Tarefas normais do projeto podem correr em cloud; apenas credenciais, tokens e `.env` ficam estritamente fora do Git e de túneis públicos.
- **Resultados confirmados a 30 de dezembro de 2026:**
  - **Colab `1×T4` (`qwen3:14b`, `capacity`):** `4/5` na carga de 5 casos (`435.92 s` c/ setup, `17.77 tok/s` quente).
  - **Kaggle `2×T4` (`qwen3.6:35b` MoE, `capacity`):** `4/5` na mesma carga (`559.15 s` c/ setup, **`68.87 tok/s` quente**, `22.53 GB` VRAM, `0.16` GPU-h).
  - **Judge live (`benchmark_judge.py`):** `3/3` em `q3` (`google/gemini-3.1-flash-lite-preview`, `<$0.01`).
  - **Tool calls locais:** validados em GPU 9B (`3.53 s`) e NPU 4B (`2.23 s`).
  - **Lote híbrido (`hybrid-live-1`):** `4/4` completos e sessão Colab libertada (`0.07` CU).
  - **OmniRoute (`:20128`) + NPU (`WORKERS=groq,omni,npu`):** **`12/12` JSON estrito em `4.7 s`** (Groq `qwen3.8-27b` + Gemini Flash + NPU local, sem GPU local). Custom Provider Nodes `local-npu`, `local-gpu`, `orchestrator` (`:8765`) e `codex` registados em `~/.omniroute/` sem fork.
  - **Frota completa híbrida (`hybrid-fleet-q30` — 7 backends em simultâneo):** `30/30` concluídas (`27/30` JSON estrito, `0` reservas ativas): `groq` (`gpt-oss-120b`) `11/11`, `codex` `4/4`, `colab 1×T4` (`qwen3:14b`) `4/4`, `kaggle 2×T4` (`qwen3.6:35b` MoE) `4/4`, `local-gpu` (`9B`) `2/2`, `local-npu` (`4B`) `2/3`, `gemini-3.8-flash` `0/2` (truncado por thinking com `max_tokens` curto; usar prefixo `no-think/` do OmniRoute para tarefas curtas).
  - **Descartados após teste real:** Lightning AI (free tier sem créditos GPU), GitHub Models (API `models.github.ai` descontinuada em jul/2026), Mistral API direta (`402` sem cartão) e Cerebras (exige cartão).
