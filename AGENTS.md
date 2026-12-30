# Instruções para agentes

Trabalha em v2.0 ou numa branch derivada. Confirma o estado com `git status` e compara com `git diff origin/main...HEAD`. Preserva o trabalho local e a main. Lê PROJECT_CONTEXT.md, ARCHITECTURE.md, CLOUD_PROVIDERS.md, ROADMAP.md e TODO.md antes de planear a próxima etapa. Comunica em português de Portugal.

Write all new or updated repository content in English, including documentation, code, comments, and commit messages. Communicate with the user in European Portuguese.

## Invariantes

- A queda de uma GPU, NPU ou endpoint nunca deve cancelar tarefas independentes. Reatribuir pedidos falhados a workers saudáveis, incluindo os que já terminaram a sua fila. Limitar tentativas quando todos falham.
- Nunca marcar uma resposta vazia como sucesso. Preservar os resultados concluídos e identificar os IDs pendentes. Não assumir execução exatamente uma vez em APIs externas.
- Manter o modo local sem dependências de GPU remota, Redis ou credenciais externas. Testar com endpoints simulados antes de usar hardware.
- Manter prompts, resultados privados, tokens e ficheiros .env fora do Git. Não expor Redis ou Ollama por túnel público. Executar código gerado apenas em isolamento. Nenhum teste automático deve consumir quotas reais.
- Os estados dos workers e a configuração devem ter uma única fonte. Evitar listas fixas de três workers no caminho v2. Corrigir o benchmark histórico apenas preservando uma referência comparável.

## Verificação

Usar Python 3.11+, instalar requirements.txt e executar `python -m unittest -v` na raiz. Testar desconexão a meio de um pedido, timeout tardio, indisponibilidade total, retoma, execução em segundo plano e limpeza cloud. Atualizar TODO.md, testes e documentação no mesmo conjunto de alterações. Separar medições reais de simulações. Nunca colocar segredos em logs, mensagens de commit ou fixtures.

## Shared handoff for Antigravity and Codex

Read [PLAN.md](PLAN.md) for the latest decisions and [PROJECT_CONTEXT.md](PROJECT_CONTEXT.md) for measured results. Use the repository root as the workspace. The local v2.0 matrix is complete and the historical comparison stopped at the user's request. Do not restart either automatically. Local routing step 2 is implemented on v2.0-local-routing. Keep roadmap phase 2 (cloud jobs), paid inference and further integrations paused until requested.

Prefer a single short local screening round within five minutes. Stop early on clear incompatibility. Keep private responses and logs in `.runs/`. Use `batch.py` with `WORKERS=gpu,npu`, `gpu` or `npu`. Preserve the reference implementation at `71d29aac`, original manifests and v1 dashboard. The legacy `bench_matrix.py` can overwrite historical results. For a requested full reproduction, follow section 4 of [the benchmark plan](benchmarks/v2/Plano_Benchmark_LLM_v2.md).
