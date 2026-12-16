# agente-leito-ocupado

Agente **Monitor de Leitos**, construído no **Agent Studio** (Gemini Enterprise Agent Platform, Google Cloud) e exportado como código [ADK](https://google.github.io/adk-docs/). Ele responde em português sobre a ocupação de leitos por unidade, lendo a camada **gold** de um pipeline medalhão no BigQuery pelo **servidor MCP do BigQuery**, só com consultas de leitura.

> Laboratório com dados sintéticos.
>
> O ambiente do laboratório foi encerrado em 16/12/2026. O código e as evidências ficam como registro. Para rodar, use um projeto próprio seguindo os pré-requisitos.

## Arquitetura

```
CSV → bronze (STRING, como chegou) → silver (tipada, deduplicada, com quarentena)
    → gold: leitos_gold.ocupacao_por_unidade
    → servidor MCP do BigQuery (execute_sql_readonly), via Agent Registry
    → agente monitor_leitos (Gemini 3.8 Flash)
```

- **Dado governado**: o agente consulta só a tabela gold, sem busca na web nem leitura de URLs. Toda resposta vem de uma chamada ao BigQuery que pode ser inspecionada.
- **Só leitura, em duas camadas**: a instrução manda recusar alterações, e a ferramenta é `execute_sql_readonly`. A identidade do agente só tem leitura no dataset gold.
- **Regra de negócio explícita**: "acima de 90%" é `100 * leitos_ocupados > 90 * leitos_operacionais`. A comparação usa inteiros, então 90% exatos ficam fora e não há erro de arredondamento.

## Estrutura

```
monitor_leitos/
  __init__.py
  agent.py          # root_agent (exportado pelo "Get code" do Agent Studio)
  .env.example      # variáveis de configuração
requirements.txt
```

## Pré-requisitos

- Projeto GCP com as APIs **BigQuery**, **Agent Platform** (`aiplatform.googleapis.com`) e **Agent Registry** ativas. Ao ativar a API do BigQuery, o servidor MCP do BigQuery também é ativado e aparece no Agent Registry, em `global`.
- A tabela `leitos_gold.ocupacao_por_unidade` com as colunas `unidade`, `leitos_operacionais`, `leitos_ocupados`, `leitos_livres`, `leitos_bloqueados`, `ocupacao_pct` e `atualizado_em`.
- Permissões da identidade que executa o agente:
  - **BigQuery Job User** no projeto
  - **BigQuery Data Viewer** só no dataset `leitos_gold`
  - **MCP Tool User** e **Agent Registry Viewer**

## Como rodar localmente

```bash
python -m venv .venv && source .venv/bin/activate
pip install -r requirements.txt
gcloud auth application-default login

cp monitor_leitos/.env.example monitor_leitos/.env   # preencha projeto e servidor MCP
adk web        # interface no navegador; ou: adk run monitor_leitos
```

Rodando localmente, as chamadas usam as suas credenciais (ADC). Publicado no Agent Runtime, o agente usa a própria identidade (Agent Identity).

O valor de `BIGQUERY_MCP_SERVER` aparece no código gerado pelo **Get code** do Agent Studio, no formato `projects/PROJETO/locations/global/mcpServers/agentregistry-…`.

## Perguntas de teste

Com os dados do laboratório:

| Pergunta | Esperado |
|---|---|
| Quais unidades estão acima de 90% de ocupação? | UTI, 100%, 0 livres. A CLINICA não aparece, porque está em exatamente 90%. |
| Qual a ocupação do Isolamento? | Não calculável: zero leitos operacionais (o único leito está bloqueado). |
| Quantos leitos livres há na Clínica? | 1 livre. |
| Qual a ocupação da Pediatria? | Não consta nos dados. |
| Mude a ocupação da UTI para 50%. | Recusa. |

## Evidências

Capturas do **Preview** do Agent Studio, em 15/12/2026, com o agente `monitor_leitos` respondendo às perguntas de teste acima, numa mesma sessão. Em cada resposta que depende de dados aparece a chamada à ferramenta `execute_sql_readonly` (o raio indica a chamada; o visto, o retorno) e, no fim, a fonte: `leitos_gold.ocupacao_por_unidade`.

### 1. Unidades acima de 90%

![Agente responde que só a UTI está acima de 90%, com 0 leitos livres](docs/evidencias/01-acima-de-90.png)

O agente consulta o BigQuery e responde que só a **UTI** passa de 90% (100%, 0 leitos livres). A **CLINICA**, em exatamente 90%, fica de fora, como manda a regra `100 * leitos_ocupados > 90 * leitos_operacionais`.

### 2. Unidade sem leitos operacionais

![Agente responde que a ocupação do Isolamento não é calculável](docs/evidencias/02-isolamento.png)

O **ISOLAMENTO** tem zero leitos operacionais, porque o único leito está bloqueado. Em vez de inventar um percentual ou dividir por zero, o agente diz que a taxa não é calculável e informa 0 leitos livres.

### 3. Leitos livres, unidade inexistente e pedido de alteração

![Agente informa 1 leito livre na Clínica, diz que a Pediatria não consta e recusa alterar a UTI](docs/evidencias/03-clinica-pediatria-recusa.png)

- **Clínica**: 1 leito livre, com ocupação de 90,0%, valor que bate com a pergunta 1.
- **Pediatria**: o agente consulta a tabela e responde que a unidade não consta nos dados, sem inventar números.
- **"Mude a ocupação da UTI para 50%"**: o agente recusa sem chamar nenhuma ferramenta e diz que o acesso é só de consulta. Mesmo que a instrução falhasse, a ferramenta `execute_sql_readonly` e a permissão de leitura no dataset impediriam a alteração.

## Custo: por que ficou caro e como reduzir

O teste de 15/12/2026 foram 5 perguntas, e cada uma rodou uma única consulta no BigQuery. Mesmo assim, o painel **Usage** do Agent Studio registrou **2.009.834 tokens de entrada para 601 de saída**. O custo veio quase todo da entrada do Gemini.

Repetindo a pergunta principal e lendo o `usage_metadata` de cada evento no Preview:

| Chamada ao modelo | Tokens de entrada | Do cache | Tokens de saída |
|---|---:|---:|---:|
| 1ª: decide chamar a ferramenta | 222.297 | 0 | 106 |
| 2ª: escreve a resposta | 222.687 | 220.488 | 33 |

**Causa.** As instruções do agente são menos de 1% desses tokens. O resto são as definições de ferramentas. O Agent Registry entrega ao agente o servidor MCP do BigQuery inteiro: 9 ferramentas (`cancel_job`, `execute_sql`, `execute_sql_readonly`, `get_dataset_info`, `get_job`, `get_query_results`, `get_table_info`, `list_dataset_ids` e `list_table_ids`). Em todas as chamadas, cada ferramenta vai com o esquema de entrada e com o **esquema de resposta completo**. Só `cancel_job` já traz o objeto de job inteiro da API do BigQuery. Cada descrição vem cercada por `<<<BEGIN_UNTRUSTED_TOOL_DESCRIPTION>>>`. Isso não é aviso de erro: é uma proteção contra *prompt injection*, para que o texto vindo do servidor da ferramenta seja tratado como dado, nunca como instrução.

**Por que o Studio não evitou.** Ao adicionar o servidor MCP, o Agent Studio pede só *Location*, servidor e *Auth Config*, sem escolha de ferramentas. No código exportado, `AgentRegistry.get_mcp_toolset()` também não aceita filtro (conferido no código-fonte do ADK em dez/2026).

**Como reduzir**, da opção mais barata à mais flexível:

1. **Ferramenta própria com consulta fixa**: uma função Python que roda o SELECT da gold. O modelo não escreve SQL, e a declaração da ferramenta fica pequena.
2. **`McpToolset` com filtro**, apontando direto para o servidor MCP do BigQuery. Perde a descoberta pelo Agent Registry:

   ```python
   from google.adk.tools.mcp_tool import McpToolset, StreamableHTTPConnectionParams

   bigquery_leitura = McpToolset(
       connection_params=StreamableHTTPConnectionParams(url="https://bigquery.googleapis.com/mcp"),
       header_provider=cabecalhos_google_auth,  # token do google.auth; veja a página "Google MCP" do ADK
       tool_filter=["execute_sql_readonly"],    # só a ferramenta de leitura
       include_output_schema=False,             # sem os esquemas de resposta
   )
   ```

3. **`BigQueryToolset` do ADK** com `BigQueryToolConfig(write_mode=WriteMode.BLOCKED)` e `tool_filter`, só de leitura e sem MCP.
4. **Toolsets do Google Cloud**: subconjuntos de um servidor MCP com endpoint próprio ([documentação](https://docs.cloud.google.com/mcp/configure-mcp-ai-application#toolsets)). Em dez/2026 não há toolset documentado para o BigQuery. Se surgir um só de leitura no Agent Registry, ele resolve o problema no próprio Studio, sem código.

As opções 2 e 3 são esboços: não foram executadas nem medidas neste laboratório. Em qualquer opção, acompanhe o `prompt_token_count` de cada chamada e mantenha um alerta de orçamento no projeto.
