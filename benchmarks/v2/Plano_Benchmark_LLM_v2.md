# Orquestração de LLMs em Linux
## Plano de benchmark da v2.0 alpha e da próxima versão

29 de dezembro de 2026 · João Eduardo · Documento de decisão e ensaio, sem alterações no GitHub

**Decisão proposta.** Congelar a [alpha no commit 71d29aac](https://github.com/dreamkatana/multi-llm-orchestrator/tree/71d29aac46dd42308971aa2f2190283a72d762c0). Medir primeiro a máquina AMD. Priorizar a recuperação de tarefas e a prevenção de submissões duplicadas. Depois medir, uma de cada vez, a gestão de quotas, a seleção por capacidade e a integração opcional de LiteLLM. A meta é concluir mais trabalho útil dentro do prazo e orçamento.

## 1. O que reutilizar

A análise foi feita sobre ficheiros de código nos commits indicados. Os projetos externos não foram instalados. Os links fixam a revisão, incluindo nos casos em que a branch principal difere da versão publicada no PyPI.

### GPU Router · reutilizar o desenho do controlador cloud

- [router/scoring.py, 455–505](https://github.com/ayushg8/gpu-router/blob/9a08f30213025c64139c24db3ab7d8f4d518a566/src/gpu_router/router/scoring.py#L455-L505) calcula horas ainda utilizáveis e tempo até à renovação. Se o saldo é suficiente para cobrir todo o tempo restante, pode dar prioridade a um trabalho curto num fornecedor normalmente reservado para trabalhos longos. Também favorece renovações próximas. Aplicar a ideia a tarefas elegíveis, considerando a procura prevista e a capacidade real de consumir o saldo.
- [quota/ledger.py](https://github.com/ayushg8/gpu-router/blob/9a08f30213025c64139c24db3ab7d8f4d518a566/src/gpu_router/quota/ledger.py#L159) reconcilia dados observados e estimativas. Guardar unidade, fonte, fiabilidade, hora da consulta e renovação. [Colab](https://github.com/ayushg8/gpu-router/blob/9a08f30213025c64139c24db3ab7d8f4d518a566/src/gpu_router/providers/colab/adapter.py#L1402) estima utilização do modo gratuito. Não transpor essa estimativa para o saldo pago Pro.
- [KaggleAdapter](https://github.com/ayushg8/gpu-router/blob/9a08f30213025c64139c24db3ab7d8f4d518a566/src/gpu_router/providers/kaggle/adapter.py#L517) associa uma tentativa a um identificador estável, regista a intenção antes do push e verifica o estado em caso de dúvida. Na [alpha](https://github.com/dreamkatana/multi-llm-orchestrator/blob/71d29aac46dd42308971aa2f2190283a72d762c0/cloud.py#L24) cada arranque cria outro identificador. Se o servidor aceitar o pedido e a ligação cair, repetir o comando pode gastar duas vezes. Esta é a primeira melhoria cloud a testar.
- O [pacote](https://github.com/ayushg8/gpu-router/blob/9a08f30213025c64139c24db3ab7d8f4d518a566/pyproject.toml) declara Python ≥3.12 e macOS. Isolar o adaptador das dependências da aplicação e manter os CLIs oficiais em ambientes próprios. Para a primeira experiência, modelar o contrato com respostas simuladas em vez de portar toda a aplicação.

### SOLLOL · adaptar os critérios de distribuição

- [pool.py](https://github.com/B-A-M-N/SOLLOL/blob/482a6a66e56088b45ae42bfc7b6f4418685a2861/src/sollol/pool.py#L943) encaminha pela natureza do pedido, desempenho e capacidades. [intelligence.py](https://github.com/B-A-M-N/SOLLOL/blob/482a6a66e56088b45ae42bfc7b6f4418685a2861/src/sollol/intelligence.py#L362) aplica pesos à memória livre e aos pedidos ativos. Uma penalização baixa ainda pode selecionar uma GPU quase cheia. Na AMD, excluir primeiro tarefas que excedam o limite de memória medido com margem.
- [gpu_redis_subscriber.py](https://github.com/B-A-M-N/SOLLOL/blob/482a6a66e56088b45ae42bfc7b6f4418685a2861/src/sollol/gpu_redis_subscriber.py#L102) ilustra atualização periódica. Testar inicialmente uma amostra a cada 5 s e expirar dados após 15 s. Dados em falta significam capacidade desconhecida. Começar com 1 pedido por dispositivo.
- Evitar instalar o [pacote completo](https://github.com/B-A-M-N/SOLLOL/blob/482a6a66e56088b45ae42bfc7b6f4418685a2861/pyproject.toml) no caminho crítico da alpha. Inclui Ray, Dask, Redis e componentes web. Os servidores locais são llama-server e Lemonade. Comparar primeiro um seletor pequeno com a distribuição atual.

### LiteLLM · testar como dependência opcional

- Na revisão analisada [Router](https://github.com/BerriAI/litellm/blob/3eab5fea2911a63d251f7d9a59fdee2661df22b0/litellm/router.py#L4) delega no núcleo Rust. [retry.rs](https://github.com/BerriAI/litellm/blob/3eab5fea2911a63d251f7d9a59fdee2661df22b0/litellm/rust/crates/router-core/src/retry.rs#L78) distingue contexto excedido, autenticação, limite de pedidos e outras classes. [router_config.py](https://github.com/BerriAI/litellm/blob/3eab5fea2911a63d251f7d9a59fdee2661df22b0/litellm/router_config.py#L40) expõe políticas por grupo.
- Preferir a API pública do SDK num ambiente de teste com versão fixada e pacote compatível com Linux x86_64. Não depender dos módulos internos de main. Verificar no pacote instalado os parâmetros de retry, fallback, timeout, contagem de chamadas HTTP e compatibilidade de ambos os endpoints AMD.
- Primeira variante com retries internos desligados e escalonador atual responsável pela reatribuição. Segunda variante com LiteLLM responsável pelas tentativas dentro do grupo, agrupando apenas modelos intercambiáveis. Não permitir que duas camadas reenviem o mesmo pedido. Identificar o fornecedor físico real até quando o proxy responde com sucesso.
- O controlador continua responsável por quotas, prazo, permissões, manifesto, estado de VMs e commit final por ID. O proxy cobre pedidos a endpoints já disponíveis. Manter caminho local direto se o proxy falhar.
- Antes de copiar código, confirmar a licença da revisão e preservar os avisos aplicáveis. GPU Router e SOLLOL declaram MIT. A [licença LiteLLM](https://github.com/BerriAI/litellm/blob/3eab5fea2911a63d251f7d9a59fdee2661df22b0/LICENSE) distingue enterprise. O plano não inclui código importado destes repositórios.

## 2. Migração para Linux

| Origem | Opção Linux | Como verificar |
|---|---|---|
| [launchd](https://github.com/ayushg8/gpu-router/blob/9a08f30213025c64139c24db3ab7d8f4d518a566/src/gpu_router/daemon/launchd.py) | Serviço de utilizador systemd para o futuro coordenador em primeiro plano. Restart on-failure com atraso, limite de reinícios e paragem limpa | Reinício simulado não repete o push. Verificar sessão terminada, arranque e persistência de credenciais. Não usar --background dentro do serviço |
| Keychain e caminhos macOS | Secret Service em desktop ou credenciais do serviço em ambiente sem interface. XDG para configuração, estado e socket | Sem chaves em logs, manifestos ou diagnósticos. Sem sessão gráfica, testar renovação de OAuth separadamente |
| Apple MPS | Radeon 860M via Vulkan e NPU XDNA 2 via Lemonade ou FastFlowLM | Confirmar modelo real e utilização durante carga. Resposta HTTP por si só não comprova aceleração |
| Telemetria NVIDIA | amdgpu via sysfs, memória do sistema e pressão de memória. XRT para a NPU se disponível. nvidia-smi apenas nos hosts NVIDIA | Identificar o dispositivo correto. Não somar RAM e VRAM na iGPU. Registar swap, zram, RAM disponível, erros OOM e concorrência |
| Estado do controlador | SQLite por máquina, com transações de reserva e identificadores únicos. Checkpointer do LangGraph por execução para o grafo | Distinguir recuperação de nós do grafo e de tarefas individuais. Avaliar Redis Streams só quando houver vários consumidores persistentes |

Referências de operação: [systemd.service](https://www.freedesktop.org/software/systemd/man/latest/systemd.service.html), [amdgpu](https://docs.kernel.org/gpu/amdgpu/driver-misc.html), [AMD XDNA](https://github.com/amd/xdna-driver), [LangGraph](https://docs.langchain.com/oss/python/langgraph/persistence), [LiteLLM](https://docs.litellm.ai/docs/router/learn/reliability).

## 3. Aproveitar quotas com trabalho útil

Manter uma fila de tarefas principais e uma fila de tarefas adiáveis já autorizadas. Exemplos de trabalho adiável incluem executar testes de regressão após alterações, comparar quantizações, reavaliar casos que falharam e verificar documentação alterada. Deduplicar por dados de entrada, tarefa, modelo e versão. Sem trabalho útil, encerrar sessões faturadas e deixar recursos livres.

| Recurso | Regra proposta |
|---|---|
| GPU e NPU locais | Priorizar dados privados. Respeitar memória partilhada, energia, temperatura e interatividade da máquina |
| Horas gratuitas e créditos pré-pagos que expiram | Dar prioridade ao saldo em risco depois de reservar capacidade para pedidos prioritários. Exigir tempo suficiente para concluir e guardar os resultados |
| Créditos pagos sem expiração próxima | Preservar se o local cumprir prazo e qualidade. Não acelerar consumo apenas por existir saldo |
| Pagamento por utilização | Usar apenas com limite autorizado e ganho demonstrável de prazo ou qualidade. Orçamento adicional inicial de zero |
| Limites de tokens por minuto | Tratar como capacidade de envio. A janela renovada não representa dinheiro perdido |
| Kaggle Benchmarks | Apenas avaliações elegíveis. Consultar limites diário e mensal e aplicar o menor saldo utilizável. Nunca contar o mesmo saldo duas vezes |

Para cada carteira, estimar excedente em risco como máximo entre zero e saldo menos reservas, procura prioritária prevista até à renovação e margem de segurança. Limitar a atribuição à capacidade realizável e ao trabalho elegível. Com 8 h remanescentes, 3 h até à renovação e uma única sessão permitida, pelo menos 5 h não são resgatáveis nessa janela. Se reservar 1 h prioritária, restam até 2 h para lotes adicionais, incluindo arranque e recolha. O custo de oportunidade não justifica uma geração sem utilidade.

Primeiro eliminar destinos incompatíveis por privacidade, finalidade, contexto, saúde, memória, orçamento e prazo. Em seguida comparar fila + arranque + transferência + geração + validação + risco de repetição. Favorecer a quota a expirar entre alternativas equivalentes. Registar a razão da escolha. Reservar o custo máximo antes do envio e reconciliar com o uso real depois. Se a operação ficou ambígua, manter a reserva até confirmar. Separar consumo incluído, desembolso adicional e energia local.

## 4. Ensaio local da alpha

O diretório `benchmarks/v2` inclui quatro manifestos, [respostas de referência](gabarito.json), um [modelo para medições](medicoes.csv) e [resultados simulados](simulacao.csv). Os pedidos são sintéticos. Nenhum deles exige acesso à Internet. Usar um terminal Bash em Linux, na raiz do repositório, com o ambiente virtual do projeto ativo. O kit já está no repositório. Guardar as medições em `.runs/`, ignorado pelo Git. Os comandos assumem os servidores locais e modelos originais. Ajustar as variáveis se a configuração local for diferente.

### Preparação

Registar o HEAD atual. O commit do kit acrescenta documentação e dados à revisão de referência. Confirmar que o código não mudou com `git diff 71d29aac HEAD -- "*.py" requirements.txt`. Se houver alterações funcionais, medir a referência num worktree separado apontando KIT para o diretório do kit na cópia atual. Evitar alterar a cópia de trabalho atual. Guardar a revisão, versões das bibliotecas, drivers, kernel, modelo, quantização, contexto, modo de energia e estado de zram. Não exportar o ambiente completo nem credenciais.

```bash
git rev-parse HEAD
git status --short
python -V
python -m unittest -v
export KIT="$PWD/benchmarks/v2"
export OUT="$PWD/.runs/benchmark/$(git rev-parse --short HEAD)-$(date +%Y%m%d-%H%M%S)"
mkdir -p "$OUT"
export GPU_API_URL=http://127.0.0.1:8088/v1/chat/completions
export NPU_API_URL=http://127.0.0.1:13305/api/v1/chat/completions
export GPU_MODEL=qwen3.5-9b NPU_MODEL=qwen3.5-4b-FLM
export GPU_API_KEY='' NPU_API_KEY='' COLAB_API_URL=''
export WORKERS=gpu,npu
python batch.py "$OUT/verificacao" --tasks "$KIT/q3.json"
python batch.py "$OUT/verificacao" --status
```

Esperar 3/3 e confirmar pelo campo worker se ambos os dispositivos participaram. Um worker pode concluir tudo sozinho se o outro falhar. Os IDs com preferência colab podem ser processados localmente pelo escalonador. A lista WORKERS controla os destinos ativos. A referência q3 é apenas um teste rápido.

### Medição repetível

Medir em primeiro plano. Com --background o cronómetro externo mede o lançamento. Usar o bloco seguinte primeiro com uma repetição se o tempo for limitado. Para a medição completa, cinco repetições por combinação, com ordem rodada. O bloco usa GNU time em /usr/bin/time. Cada execução escreve numa pasta nova. O diretório OUT deve mudar ao repetir uma campanha.

```bash
modes=(gpu npu gpu,npu)
for suite in q12 q30 q30-320
do
  for rep in 1 2 3 4 5
  do
    for pos in 0 1 2
    do
      mode=${modes[$(((rep + pos - 1) % 3))]}
      run="$OUT/$suite-$mode-$rep"
      WORKERS="$mode" /usr/bin/time -f '%e' -o "$run.segundos" \
        python -u batch.py "$run" --tasks "$KIT/$suite.json" \
        > "$run.log" 2>&1
      echo "$?" > "$run.exit"
    done
  done
done
```

A matriz completa representa 45 lotes e 1 080 pedidos lógicos antes de retries. Fazer primeiro apenas q12 em cada modo. Não continuar com hardware que apresente pressão de memória persistente. Fazer um aquecimento por dispositivo com q3 antes da campanha quente. Separar as medições frias feitas após confirmar que o modelo foi descarregado. Não reiniciar serviços em uso para simular falhas.

### Verificação de qualidade

O bloco a seguir lê apenas JSON. Não executa conteúdo das respostas. Produz uma linha por lote, incluindo os que ficaram sem respostas. Aceita ordem diferente das chaves dos objetos e distingue booleanos, inteiros e strings. O formato foi escolhido para testar instruções e tipos. Não mede competência geral de programação.

```bash
python - "$KIT" "$OUT" <<'PY'
import csv, json, pathlib, sys
kit, out = map(pathlib.Path, sys.argv[1:])
def read(path):
    return json.loads(path.read_text(encoding="utf-8"))
def canonical(value):
    return json.dumps(value, sort_keys=True, ensure_ascii=False)
gold = read(kit / "gabarito.json")
with (out / "resumo.csv").open("w", newline="") as stream:
    writer = csv.writer(stream)
    writer.writerow(["run","exit","pedidos","recebidos","certos","pendentes","extras","s","certos_min"])
    for timing in sorted(out.glob("*.segundos")):
        folder = timing.with_suffix("")
        suite = folder.name.split("-")[0]
        ids = {x["id"] for x in read(kit / (suite + ".json"))}
        path = folder / "results.json"
        results = read(path) if path.exists() else {}
        received = ids.intersection(results)
        correct = 0
        for key in received:
            try:
                value = json.loads(results[key]["answer"])
                correct += canonical(value) == canonical(gold[key])
            except (KeyError, TypeError, ValueError):
                pass
        seconds = float(timing.read_text().splitlines()[-1])
        code = timing.with_suffix(".exit").read_text().strip()
        writer.writerow([folder.name,code,len(ids),len(received),correct,
                         len(ids-received),len(results.keys()-ids),seconds,
                         round(60*correct/seconds,3) if seconds else ""])
PY
```

O prefixo q30 é partilhado pelos ensaios de 160 e 320 tokens. Os IDs e os prompts são intencionalmente idênticos. Comparar a diferença de duração, correção e truncagem. Um limite mais alto não implica que o modelo use todos os tokens. Nos ensaios formais, manter cache de respostas desativada e documentar cache de prefixos.

### Segundo plano e retoma

```bash
WORKERS=gpu,npu python batch.py "$OUT/bg" --tasks "$KIT/q12.json" --background
python batch.py "$OUT/bg" --status
tail -n 15 "$OUT/bg/worker.log"
```

Repetir --status até conclusão ou falha. Se o processo terminou com tarefas pendentes, retomar com `WORKERS=gpu,npu python batch.py "$OUT/bg"` sem --tasks. Confirmar que os IDs já gravados e o respetivo conteúdo permanecem iguais. O estado indica contagem, não prova que o PID está vivo. O bloqueio abrange apenas a pasta do lote. Evitar outro lote no mesmo dispositivo durante medições.

### Carga de desenvolvimento

Separar os exercícios JSON de uma coleção fixa de dez casos de programação, cada um com três artefactos, por exemplo uma função de transformação, testes e documentação. Congelar os enunciados, entradas, saídas esperadas e rubrica antes de executar a alpha. Avaliar com as mesmas verificações determinísticas nas duas versões. Para os seis artefactos do LangGraph, verificar contrato HTTP, HTML, CSS, KPIs, README e smoke test. O validador atual só faz verificações estáticas. Um teste funcional exige isolamento sem credenciais, sem acesso à rede externa e com limites de CPU, memória e duração. Não executar código gerado diretamente no computador.

## 5. Experiências incrementais da próxima versão

Planeamento da v2.1. A sessão atual termina com o relatório local da v2.0.

| Variante | Mudança isolada | Pergunta principal |
|---|---|---|
| A0 | Commit fixo, GPU e NPU separadas | Qual o melhor dispositivo por classe de tarefa? |
| A1 | Mesmo commit, GPU + NPU | Ganham capacidade ou disputam RAM e energia? |
| B1 | Erros classificados e circuito com recuperação | Uma entrada inválida deixa os restantes workers disponíveis? |
| B2 | B1 + seletor por memória e latência | Reduz OOM e o tempo até à última tarefa? |
| B3 | B1 + LiteLLM, mantendo seletor base | Compensa a sobrecarga? Há duplicação de tentativas? |
| B4 | Melhor variante local + controlo de jobs e quotas em simulação | Há submissão duplicada, excesso de orçamento ou trabalho prioritário atrasado? |
| B5 | Cloud real, um fornecedor de cada vez | A partir de que tamanho de lote a cloud compensa? |
| B6 | Configuração vencedora com local, cloud e API autorizada | Melhora a produção útil sem degradar o atendimento interativo? |

Comparar B2 e B3 separadamente com B1 antes de combinar. Manter um grupo de controlo A1 em cada campanha. No futuro testar 60 e 120 tarefas com novos casos, identificadores únicos e referência congelada. Para T4 comparar duas instâncias independentes, uma GPU isolada e modelo distribuído, se couber. Separar efeito do modelo do efeito do hardware. Repetir com o mesmo modelo e contexto quando possível. Registar o hardware efetivo, não apenas o solicitado.

**Ensaio de quotas com relógio virtual.** Reproduzir sete dias com a mesma chegada de tarefas, calendário e preços em três políticas. P0 escolhe local primeiro. P1 escolhe o menor tempo previsto. P2 acrescenta saldos em risco e reserva prioritária. Incluir janelas diárias e mensais simultâneas, saldo desconhecido, créditos sem expiração, limite por minuto, pico de trabalho antes da renovação e mudança de dia no fuso do fornecedor. Simular duas tentativas concorrentes sobre o último crédito. Medir dinheiro incremental, saldo resgatável efetivamente aproveitado e atrasos. A política perde se inventar trabalho, gastar acima do teto ou atrasar prioridades para maximizar ocupação.

**Progresso cloud.** Fazer primeiro as preparações sem --submit. Depois, apenas com orçamento confirmado, medir fila, instalação, transferência de pesos, carga, primeira resposta, geração, recolha e encerramento. Em Kaggle a alpha termina o comando após push. O fim do ensaio é a última resposta validada localmente e a libertação confirmada. Em Colab registar também uma eventual falha do stop. Não misturar sessão fria e quente. Se o custo fixo é F segundos e a diferença de tempo por tarefa é d positiva, a aproximação inicial para o ponto de equilíbrio é F/d tarefas. Confirmar com medições perto desse tamanho, incluindo falhas.

## 6. Matriz de falhas e critérios de decisão

| Falha controlada | Resultado exigido |
|---|---|
| Ligação da GPU perdida na quarta chamada | O outro worker recebe o ID interrompido. 30/30 respostas com um worker saudável |
| Timeout quando o outro worker já está livre | Redistribuição sem bloqueio indefinido. Medir do início da falha à recuperação |
| Todos indisponíveis e depois regresso de um | Tentativas limitadas, IDs pendentes visíveis, retoma sem repetir sucessos persistidos |
| Input inválido ou HTTP 400 determinístico | Marcar o pedido inválido. Os pedidos válidos seguintes continuam nos dois workers |
| 401, 403, 429, 5xx, resposta vazia | Distinguir credenciais, limite temporário, indisponibilidade e conteúdo inválido. Sem rotação para contornar permissões |
| Queda do controlador após submissão e antes da confirmação | Consultar o identificador remoto, sem segundo push nem nova reserva cega |
| Resposta parcial, tardia ou ID desconhecido | Preservar sucessos, rejeitar extras e contabilizar custo de eventuais duplicados |
| Memória insuficiente e telemetria antiga | Simular métricas, reduzir concorrência ou recuar para destino seguro. Não provocar OOM real |
| Falha do Redis ou do proxy | Caminho local funcional e reconciliação sem perda de IDs persistidos |

**Métrica primária.** Tarefas corretas únicas por minuto de relógio, desde o lançamento até à gravação final. Mostrar também corretas / submetidas, pendentes, tentativas por ID, tempo de recuperação, custo incremental por resultado correto, energia por resultado quando mensurável e quota expirada evitável. Sem respostas corretas, o custo por resultado fica indefinido. Explicitar o custo total.

**Instrumentação.** A alpha grava worker e resposta. O log indica tempo acumulado desde o início do dispatch, não latência individual. Não deduzir p95 por pedido desses valores. Para a futura versão registar eventos monotónicos por id, tentativa e fornecedor, com envio, primeira resposta, fim e gravação. Tokens desconhecidos ficam em branco. Medir tempo até ao primeiro token apenas quando houver streaming real. Registar erros sem guardar prompts sensíveis. Um ficheiro final por ID não demonstra ausência de faturação duplicada.

**Como decidir.** Comparar medianas e amplitude das cinco repetições por modo. Para a decisão final, repetir pelo menos dez pares alternados e apresentar diferenças emparelhadas. Reservar p95 para grupos com pelo menos 100 observações de latência individual. Os limites seguintes são propostas, a calibrar com a alpha.

- Zero perdas de resultados persistidos, zero submissões remotas duplicadas nos testes de reconciliação e zero ultrapassagens de orçamento. Qualquer falha bloqueia a promoção.
- Nos 30 casos de referência, não reduzir o número de respostas corretas face ao controlo. Para ampliar a avaliação, usar casos novos e uma rubrica congelada.
- Aceitar uma otimização de desempenho com ganho mediano de pelo menos 10% em corretas/min ou poupança de pelo menos 15% por resultado correto, sem piorar o p95 interativo em mais de 10% quando houver amostra. Se o custo direto inicial for zero, comparar latência ou energia. Melhorias de segurança e recuperação são avaliadas pela matriz de falhas.
- Se o resultado oscilar ou for inconclusivo, manter o caminho direto e repetir. Não misturar os números históricos de tokens/s da v1 com as tarefas JSON da v2.

## 7. Evidência recolhida antes da implementação

Linux x86_64, Python 3.12.16. Os seis testes existentes passaram. Em seguida foi exercitado diretamente o dispatch da alpha com 30 IDs, cinco repetições por cenário e respostas simuladas. Tempos artificiais por pedido de 5 ms e 10 ms. Sem inferência, rede externa, persistência de lote ou GPU real nesta simulação. Os valores medem apenas o comportamento do coordenador.

| Cenário | IDs concluídos | Tentativas | Mediana em ms |
|---|---:|---:|---:|
| GPU simulada | 30 | 30 | 166,8 |
| NPU simulada | 30 | 30 | 335,4 |
| Ambas | 30 | 30 | 121,4 |
| GPU falha no quarto pedido | 30 | 31 | 319,6 |
| Ambos falham | 0 | 2 | 12,0 |
| Uma tarefa lança ValueError em qualquer worker | 29 | 31 | 329,6 |

O último cenário mostra que uma falha ligada ao conteúdo afasta workers saudáveis durante a ronda. A próxima versão deve separar erro do pedido, erro transitório e falha do fornecedor. Os resultados da simulação não estimam o desempenho da Radeon ou da NPU.

**Referências do projeto.** [Coordenador](https://github.com/dreamkatana/multi-llm-orchestrator/blob/71d29aac46dd42308971aa2f2190283a72d762c0/resilient_pool.py#L80), [persistência](https://github.com/dreamkatana/multi-llm-orchestrator/blob/71d29aac46dd42308971aa2f2190283a72d762c0/batch.py#L29) e [benchmark histórico](https://github.com/dreamkatana/multi-llm-orchestrator/blob/71d29aac46dd42308971aa2f2190283a72d762c0/bench_matrix.py#L71). O último usa executor próprio, faz break em erro, reporta o número solicitado e pode substituir docs/benchmark_results.json. Usar apenas num worktree separado para referência histórica.
