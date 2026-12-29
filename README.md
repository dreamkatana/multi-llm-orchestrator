# Multi-LLM Orchestrator · 2.0.0-alpha.1

Esta branch acrescenta um coordenador tolerante a falhas, lotes retomáveis em segundo plano e preparação de jobs remotos. A [main](https://github.com/dreamkatana/multi-llm-orchestrator/tree/main) mantém a implementação original. [Comparar versões](https://github.com/dreamkatana/multi-llm-orchestrator/compare/main...v2.0).

## Arranque local

Usar Python 3.11+ na raiz do repositório, de preferência num ambiente virtual. Iniciar os servidores locais que estiverem disponíveis. Copiar .env.example para .env apenas se ainda não existir e adaptar WORKERS. O Colab fica inativo sem URL.

```sh
python -m pip install -r requirements.txt
python -m unittest -v
python batch.py .runs/demo --tasks tasks.example.json --background
python batch.py .runs/demo --status
```

O comando inicial cria um diretório novo. O PID confirma o arranque, não a conclusão. Consultar .runs/demo/worker.log e results.json. Para retomar depois de uma falha, executar `python batch.py .runs/demo --background` sem --tasks. Manter o manifesto e os resultados juntos e não editar o manifesto de um lote iniciado. O ficheiro de bloqueio impede dois coordenadores em simultâneo no mesmo diretório. A máquina e os servidores precisam de permanecer ligados. A retoma após reiniciar a máquina é manual.

Para testar o fluxo de seis artefactos, executar `python langgraph_pool.py`. A validação nesta alpha é estática. Não prova que o endpoint responde. A retoma por ID pertence ao batch.py. Ver [arquitetura](ARCHITECTURE.md), [cloud](CLOUD_PROVIDERS.md), [contexto](PROJECT_CONTEXT.md), [plano](ROADMAP.md), [tarefas](TODO.md) e [instruções para agentes](AGENTS.md).

## Referência histórica da v1

As medições, nomes de hardware e instruções seguintes descrevem a versão original. bench_matrix.py e worker_pool_demo.py continuam como referências da v1. O guia de arranque acima aplica-se à v2.

# Multi-LLM Orchestrator (LangGraph + Work-Stealing Pool)

Heterogeneous multi-LLM orchestration combining **Remote Cloud GPU (OpenAI-compatible)**, **Local iGPU (AMD Radeon 860M via Vulkan)**, and **Local NPU (AMD XDNA 2 via FastFlowLM)** in a unified **Work-Stealing** worker pool with **LangGraph** state management and automatic **Clarify/Retry** routing.

## Key Results (Measured)
- **3.39x Speedup** on 12 tasks: **41.44s** (`40.92 tok/s`) with Full Parallel + Work-Stealing vs `140.29s` (`13.69 tok/s`) Sequential GPU.
- **Peak Throughput**: **48.68 tok/s** on 30 tasks (`max_tokens=320`, `7,336 tokens`, 7 stolen tasks).
- **Fault Tolerance**: Survived a local GPU OOM kill during a heavy 30-task run by automatically routing remaining tasks to Colab + NPU; tuning GPU context to `4K` + `zram` (`zstd`) eliminated OOMs completely (0 errors).

See the interactive dashboard in [`docs/index.html`](docs/index.html) (ready for **GitHub Pages**).

## Architecture
1. **Planner (`colab` / `qwen3:14b`)**: Breaks a goal into small, independent tasks.
2. **Work-Stealing Pool (`colab` + `gpu` + `npu`)**: Each worker pulls from its own queue and steals from slower/failed peers when idle.
3. **Clarify Node**: If any worker returns a doubt/error, the task is routed for clarification and re-queued.
4. **Aggregator**: Consolidates all outputs into the target directory.

## Quick Start

### 1. Setup Environment
```bash
python3 -m venv .venv
source .venv/bin/activate
pip install langgraph langgraph-cli
```

### 2. Start Local / Remote Endpoints
- **GPU (`:8088`)**: `llama-server` (`Qwen3.5-9B`, `-c 4096 -ctk q8_0 -ctv q8_0`)
- **NPU (`:13305`)**: `lemonade` (`qwen3.5-4b-FLM`)
- **Remote GPU (optional)**: Any OpenAI-compatible `/v1/chat/completions` endpoint configured in `.env`.

### 3. Run LangGraph Studio UI
```bash
langgraph dev
```
Open the Studio UI URL printed in the terminal and submit a `goal` (e.g., `"Create a Python CLI port scanner with tests"`).

### 4. Run the Benchmark Matrix
```bash
python3 bench_matrix.py
```
Results are saved to `docs/benchmark_results.json` and visualized in `docs/index.html`.
