# Arquitetura v2.0.0-alpha.1

## Caminhos executáveis

```mermaid
flowchart TD
    A["batch.py · manifesto imutável"] --> C["dispatch · coordenador"]
    B["LangGraph · plano e artefactos"] --> C
    C --> D["Endpoint preferido"]
    C --> E["Outro worker livre"]
    D -->|falha| F["Tarefa pendente"]
    F --> C
    D -->|sucesso| G["Gravação atómica"]
    E -->|sucesso| G
    G --> H["Resultados JSON do lote"]
    G --> I["Ficheiros do grafo e validação"]
```

O diagrama representa dois consumidores do mesmo módulo. Cada execução tem o seu coordenador. cloud.py gera uma cópia autónoma do coordenador para um lote separado. A submissão remota ainda não faz parte do grafo local.

## Registo e execução

resilient_pool.registry lê WORKERS e, para cada nome, as variáveis PREFIX_API_URL, PREFIX_MODEL, PREFIX_API_KEY opcional e PREFIX_TIMEOUT em segundos. URL completa OpenAI Chat Completions, sem streaming. Apenas HTTP de loopback ou HTTPS remoto. O timeout de socket não estabelece um prazo absoluto para toda a operação. O ficheiro .env da raiz é carregado sem substituir o ambiente do processo. O endpoint Colab fica desativado se vazio. Para adicionar um quarto worker, configurar por exemplo EXTRA_API_URL e EXTRA_MODEL e acrescentar extra a WORKERS.

dispatch atribui primeiro trabalho preferencial, depois permite que qualquer worker livre retire tarefas pendentes. Há um pedido por worker por ronda. O coordenador espera pelo primeiro resultado disponível. Em caso de erro exclui o worker até à próxima chamada de dispatch e recoloca a tarefa. Se todos falharem devolve os IDs em falta. Não há deteção de falhas de hardware fora dos pedidos HTTP. A reposição de um servidor é reconhecida na ronda seguinte.

## Persistência e limites

- batch.py aceita uma lista de objetos com id único, prompt, worker preferido opcional e max_tokens positivo opcional. O coordenador grava results.json por substituição atómica após cada sucesso. Em caso de indisponibilidade total termina com código 2 em primeiro plano. Na retoma salta IDs persistidos. Uma falha entre a resposta e a gravação pode repetir um pedido. Nunca reutilizar o mesmo diretório com prompts diferentes.
- O processo em segundo plano fica separado do terminal. --status mostra progresso, não verifica se o processo está vivo. O código de saída do lançador não é o resultado do lote. Verificar worker.log e a contagem final.
- langgraph_pool.py usa o mesmo escalonador para planner, geração e clarificação. Mantém estado JSON e cópia opcional no Redis local. Uma validação falhada permite uma nova ronda. O validador rejeita ficheiros em falta mesmo se houver versões antigas no disco. Compila Python sem o executar, verifica lista JSON e conteúdo não vazio. Testes funcionais isolados ainda estão pendentes.
- O grafo usa um diretório global e uma chave Redis por defeito. Evitar grafos simultâneos no mesmo destino. A exclusão mútua do batch.py só abrange um diretório de lote. Vários lotes podem disputar o mesmo hardware.

## Destino planeado

Redis Streams privado com consumidores, confirmação após persistência, recuperação de tarefas abandonadas, IDs idempotentes e isolamento por projeto. Apenas o controlador local acede ao Redis. Os adaptadores cloud trocam manifestos e resultados. Um gestor de quotas decide se o tempo de espera, transferência e carregamento compensa o ganho de geração. O avaliador opcional recebe casos de benchmark autorizados e nunca bloqueia a entrega dos resultados locais.
