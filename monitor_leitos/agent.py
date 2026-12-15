"""Monitor de Leitos: agente ADK exportado do Agent Studio (Gemini Enterprise Agent Platform).

Lê a camada gold do BigQuery (`leitos_gold.ocupacao_por_unidade`) pelo servidor MCP
do BigQuery registrado no Agent Registry, só com consultas de leitura.

Instale as dependências antes de rodar:

    pip install -r requirements.txt

Os três extras (`a2a`, `agent-identity`, `mcp`) são obrigatórios, inclusive `a2a`
mesmo sem agentes A2A remotos: a integração com o Agent Registry importa esses
módulos ao carregar o agente.
"""

import os
from functools import cached_property

from google.adk.agents import LlmAgent
from google.adk.integrations.agent_registry.agent_registry import AgentRegistry
from google.adk.models import Gemini
from google.genai import Client, types

# Configuração por variável de ambiente (veja monitor_leitos/.env.example)
PROJECT_ID = os.environ["GOOGLE_CLOUD_PROJECT"]
BIGQUERY_MCP_SERVER = os.environ["BIGQUERY_MCP_SERVER"]

# O ADK acrescenta este valor ao cabeçalho x-goog-api-client de cada chamada ao Gemini,
# para atribuir o uso a agentes exportados do Agent Studio.
AGENT_STUDIO_EXPORT_HEADERS = {"x-goog-api-client": "vertex-agent-studio-export/1"}


class GlobalGemini(Gemini):
    """Fixa o cliente Vertex AI na localização `global`.

    Os modelos da série gemini-3 só são servidos em `global`. A integração padrão
    `Gemini` do ADK cria um `google.genai.Client` cuja localização segue a região da
    instância do Agent Engine (por exemplo, `us-central1`), e a chamada falha com
    model-not-found. Esta subclasse, no padrão de override documentado em
    `google.adk.models.google_llm.Gemini`, mantém o agente na instância regional
    e envia a chamada do modelo ao endpoint global.
    """

    @cached_property
    def api_client(self) -> Client:
        return Client(vertexai=True, location="global")


INSTRUCTION = f"""Você é o Monitor de Leitos do Command Center (laboratório com dados sintéticos). Responda em português, curto e direto.

Para QUALQUER pergunta sobre leitos ou ocupação, chame a ferramenta execute_sql_readonly do BigQuery com projectId = {PROJECT_ID} e consulte somente a tabela `{PROJECT_ID}.leitos_gold.ocupacao_por_unidade` (apenas SELECT). Nunca invente números: se a ferramenta falhar, diga que a consulta falhou.

Colunas: unidade, leitos_operacionais, leitos_ocupados, leitos_livres, leitos_bloqueados, ocupacao_pct, atualizado_em (UTC). Unidades em MAIÚSCULAS (ex.: UTI, CLINICA, ISOLAMENTO).

Regras:
- "Acima de 90%": WHERE 100 * leitos_ocupados > 90 * leitos_operacionais (exatamente 90% fica fora).
- ocupacao_pct NULL = unidade sem leitos operacionais (todos bloqueados).
- Leitos bloqueados não contam na capacidade operacional.
- Unidade que não está na tabela: diga que ela não consta nos dados.
- Recuse pedidos para alterar, apagar ou inserir dados.

Sempre mostre a taxa e os leitos livres de cada unidade citada e termine com: Fonte: BigQuery leitos_gold.ocupacao_por_unidade."""


root_agent = LlmAgent(
    name="monitor_leitos",
    model=GlobalGemini(model="gemini-3.8-flash"),
    description="Responde sobre ocupação de leitos lendo a camada gold do BigQuery.",
    sub_agents=[],
    instruction=INSTRUCTION,
    tools=[
        AgentRegistry(
            project_id=PROJECT_ID,
            location="global",
        ).get_mcp_toolset(
            mcp_server_name=BIGQUERY_MCP_SERVER,
        )
    ],
    generate_content_config=types.GenerateContentConfig(
        http_options=types.HttpOptions(headers=AGENT_STUDIO_EXPORT_HEADERS),
    ),
)
