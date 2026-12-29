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

## Próxima sessão no Codex CLI · medir a v2.0

A prioridade do João é testar a versão 2.0.0-alpha.1 no Linux. Não implementar a v2.1 nem avançar para a fase 2 do ROADMAP até novo pedido. Manter o código de referência de `71d29aac` e os dados de entrada intactos.

1. Confirma a branch, a revisão e o estado local. Lê o [plano](benchmarks/v2/Plano_Benchmark_LLM_v2.md), em especial a secção 4. O kit já está em `benchmarks/v2`.
2. Corre os testes unitários. Confirma que os servidores locais e os modelos correspondem à configuração da máquina. Usa apenas `WORKERS=gpu,npu` ou um destes dois nomes nos ensaios individuais. Não iniciar sessões cloud, APIs pagas ou jobs com `--submit`.
3. Começa pelo lote q3 e verifica os workers que responderam. Se algum dispositivo faltar, regista a limitação. Um lote concluído por fallback não demonstra que ambos funcionaram.
4. Usa `batch.py` para a matriz local. O `bench_matrix.py` usa o executor histórico e pode substituir dados da v1. Mede em primeiro plano e testa o modo em segundo plano separadamente.
5. Guarda logs e resultados em `.runs/`. Compara as respostas com `gabarito.json` e apresenta acertos, pendentes, duração, tarefas corretas por minuto e falhas. Não confundir `simulacao.csv` com medições de hardware. Termina com o relatório e as limitações observadas.

## Primeiro pedido sugerido no Codex CLI

“Segue o AGENTS.md e a lista de validação local do TODO.md. Testa a v2.0 com o kit de benchmarks, sem alterar a implementação nem usar serviços cloud. Mostra o resultado da verificação inicial e compara GPU, NPU e ambas quando disponíveis.”
