# Instruções para agentes

Trabalha em v2.0 ou numa branch derivada. Confirma o estado com `git status` e compara com `git diff origin/main...HEAD`. Preserva o trabalho local e a main. Lê PROJECT_CONTEXT.md, ARCHITECTURE.md, CLOUD_PROVIDERS.md, ROADMAP.md e TODO.md antes de planear a próxima etapa. Comunica em português de Portugal.

## Invariantes

- A queda de uma GPU, NPU ou endpoint nunca deve cancelar tarefas independentes. Reatribuir pedidos falhados a workers saudáveis, incluindo os que já terminaram a sua fila. Limitar tentativas quando todos falham.
- Nunca marcar uma resposta vazia como sucesso. Preservar os resultados concluídos e identificar os IDs pendentes. Não assumir execução exatamente uma vez em APIs externas.
- Manter o modo local sem dependências de GPU remota, Redis ou credenciais externas. Testar com endpoints simulados antes de usar hardware.
- Manter prompts, resultados privados, tokens e ficheiros .env fora do Git. Não expor Redis ou Ollama por túnel público. Executar código gerado apenas em isolamento. Nenhum teste automático deve consumir quotas reais.
- Os estados dos workers e a configuração devem ter uma única fonte. Evitar listas fixas de três workers no caminho v2. Corrigir o benchmark histórico apenas preservando uma referência comparável.

## Verificação

Usar Python 3.11+, instalar requirements.txt e executar `python -m unittest -v` na raiz. Testar desconexão a meio de um pedido, timeout tardio, indisponibilidade total, retoma, execução em segundo plano e limpeza cloud. Atualizar TODO.md, testes e documentação no mesmo conjunto de alterações. Separar medições reais de simulações. Nunca colocar segredos em logs, mensagens de commit ou fixtures.

## Primeiro pedido sugerido no Codex CLI

“Lê estes seis documentos, confirma a branch e executa os testes. Implementa o primeiro item aberto da fase 2 com um cliente Kaggle simulado. Mantém o fallback local e mostra o diff e os testes antes de qualquer job real.”
