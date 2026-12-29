# Operação cloud

## Antes da primeira execução

O modo de preparação apenas grava ficheiros locais. --submit envia os prompts no código do job e pode gastar quota. Usar dados sintéticos ou autorizados e uma pasta nova dentro de .runs. Não incluir chaves nos prompts. A alpha não verifica saldo antes da submissão. Confirmar permissões e utilização aceitável. Em máquinas Windows usar um ambiente Linux compatível para o CLI do Colab. O runtime remoto pressupõe Linux amd64, nvidia-smi, Internet, curl, tar e permissões de instalação de zstd e Ollama. A instalação atual usa a distribuição corrente do Ollama. Fixar versões e validar integridade antes de produção.

```sh
python cloud.py kaggle tasks.example.json .runs/preparar-k
python cloud.py colab tasks.example.json .runs/preparar-c
```

O código gerado arranca Ollama apenas em loopback. Cada GPU elegível recebe uma instância com contexto 8192 e um pedido simultâneo. A primeira T4 com memória suficiente recebe Qwen3 14B e a segunda 8B. Com 36 000 MiB livres ou mais usa 32B. São heurísticas. Verificar VRAM, offload, tempo de download e qualidade antes de aumentar contexto. results.json guarda respostas e missing.json indica tarefas pendentes se o processo chegar ao fim. Uma VM interrompida pode perder ficheiros ainda não transferidos.

## Kaggle

Instalar a [CLI](https://github.com/Kaggle/kaggle-cli) em ambiente separado no PATH. Usar kaggle auth login ou KAGGLE_API_TOKEN num gestor de segredos. A conta indicava 45 h semanais de GPU incluindo 15 h promocionais associadas ao Colab Pro, 20 h TPU, cerca de 214 GB para datasets privados e outro tanto para modelos. O bónus não descontava unidades Colab. Confirmar valores e disponibilidade atuais. Abrir o editor Colab sobre um servidor Kaggle usa o mesmo backend.

```sh
kaggle quota --format json
python cloud.py kaggle tasks.example.json .runs/k1 --submit
kaggle kernels status mreduardo/SLUG
kaggle kernels output mreduardo/SLUG -p .runs/k1/output
```

Substituir mreduardo/SLUG pelo identificador completo impresso. O script gera um kernel privado novo por submissão para a conta mreduardo, solicita NvidiaTeslaT4 e limita o job a 7200 s. Verificar o proprietário antes de usar noutra conta. Acompanhar até conclusão antes de obter resultados. O push não aguarda o fim. Ainda não há recolha automática, limpeza de kernels nem reenvio local dos IDs remotos. Não repetir o push às cegas se houver falha de rede. Ver [kernels](https://github.com/Kaggle/kaggle-cli/blob/main/docs/kernels.md) e [política](https://www.kaggle.com/aup).

## Colab Pro

Instalar [google-colab-cli](https://github.com/googlecolab/google-colab-cli) e concluir OAuth numa sessão interativa. Confirmar saldo positivo e [regras do Colab](https://research.google.com/colaboratory/faq.html). O exemplo solicita T4, executa o script, descarrega os dois ficheiros e pede o encerramento em finally após criação bem-sucedida.

```sh
python cloud.py colab tasks.example.json .runs/c1 --submit
colab sessions
```

Se o controlador for interrompido ou o encerramento falhar, verificar a sessão e usar `colab stop -s NOME` com o nome impresso. O fluxo atual é síncrono no controlador. A biblioteca google.colab.ai é uma hipótese de avaliação dentro do runtime, ainda sem integração.

## Kaggle Benchmarks

Os valores comunicados eram 10 USD por dia e 100 USD por mês para inferência, separados da GPU. Não representam saldo transferível ou acesso geral para Cline. Confirmar elegibilidade e lista local. Usar um diretório privado fora do projeto, Python 3.11+ e os pacotes kaggle e kaggle-benchmarks atualizados.

```sh
kaggle benchmarks quota --format json
kaggle benchmarks init -y
kaggle benchmarks tasks models
python example_task.py
kaggle benchmarks auth -y
```

O exemplo pode consumir quota. init escreve .env com MODEL_PROXY_URL, MODEL_PROXY_API_KEY, MODEL_PROXY_EXPIRY_TIME, LLM_DEFAULT, LLM_DEFAULT_EVAL e LLMS_AVAILABLE. O token local só permite o subconjunto indicado. auth renova credenciais. Não imprimir ou versionar estes valores. [Referência](https://github.com/Kaggle/kaggle-cli/blob/main/docs/benchmarks.md).

Proposta de orçamento interno de 3 USD/dia, 90 USD/mês e reserva de 10 USD. Desativar a avaliação quando o saldo for desconhecido. Avaliar correção, manutenção, requisitos, segurança, testes e documentação com casos fixos. Separar o parecer do modelo dos testes determinísticos. Este adaptador ainda não está implementado.
