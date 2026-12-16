# agente-leito-ocupado

Agente **Monitor de Leitos**, construído no **Agent Studio** (Gemini Enterprise Agent Platform, Google Cloud) e exportado como código [ADK](https://google.github.io/adk-docs/). Ele responde em português sobre a ocupação de leitos por unidade, lendo a camada **gold** de um pipeline medalhão no BigQuery pelo **servidor MCP do BigQuery**, só com consultas de leitura.

> Laboratório com dados sintéticos.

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
