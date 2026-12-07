import asyncio
import json
from pathlib import Path

import pytest

import backend.app.agents as agents
from backend.app.agents import (
    AgentError,
    CoordinatorAgent,
    DiagnosticsAgent,
    GeminiClient,
    KnowledgeAgent,
)
from backend.app.schemas import (
    DiagnosticsResult,
    KnowledgeResult,
    Location,
    ModelCallResult,
    ModelTokenUsage,
    Priority,
    ResolutionProposal,
    TicketClassification,
    TicketCreate,
)


ROOT = Path(__file__).resolve().parents[1]


def ticket() -> TicketCreate:
    return TicketCreate(
        solicitante_id="STU-DEMO",
        asunto="La PC no enciende",
        descripcion="La PC-08 no enciende durante la práctica del laboratorio.",
    )


def test_knowledge_agent_returns_contract_and_relevant_article():
    agent = KnowledgeAgent(ROOT / "backend" / "data" / "knowledge_base.json")

    result = asyncio.run(agent.run(ticket()))

    assert isinstance(result, KnowledgeResult)
    assert result.fuente == "base_local_curada"
    assert result.articulos[0].id == "KB-HW-001"

    mouse_ticket = TicketCreate(
        solicitante_id="STU-DEMO",
        asunto="El mouse no funciona",
        descripcion="El puntero no responde en la PC.",
    )
    mouse_result = asyncio.run(agent.run(mouse_ticket))
    assert mouse_result.articulos[0].id == "KB-HW-002"

    unrelated_ticket = TicketCreate(
        solicitante_id="STU-DEMO",
        asunto="La impresora imprime hojas vacías",
        descripcion="La impresora del laboratorio no imprime el documento.",
    )
    assert asyncio.run(agent.run(unrelated_ticket)).articulos == []


def test_knowledge_agent_reports_malformed_article(tmp_path):
    fixture = tmp_path / "knowledge.json"
    fixture.write_text(
        '[{"id":"KB-1","title":"Falla del equipo","keywords":["enciende"]}]',
        encoding="utf-8",
    )
    agent = KnowledgeAgent(fixture)

    with pytest.raises(AgentError, match="no cumple el contrato"):
        asyncio.run(agent.run(ticket()))


def test_diagnostics_agent_returns_fixture_and_explicit_unknown():
    agent = DiagnosticsAgent(ROOT / "backend" / "data" / "diagnostics.json")

    known = asyncio.run(
        agent.run(Location(salon="B-204", codigo_pc="PC-08"))
    )
    unknown = asyncio.run(
        agent.run(Location(salon="A-100", codigo_pc="PC-99"))
    )
    unrelated = asyncio.run(
        agent.run(
            Location(salon="B-204", codigo_pc="PC-08"),
            issue_text="El mouse no responde.",
        )
    )

    assert isinstance(known, DiagnosticsResult)
    assert known.estado == "REPORTE_PREVIO"
    assert known.es_simulado is True
    assert unknown.estado == "SIN_DATOS"
    assert unrelated.estado == "SIN_DATOS"


def test_diagnostics_agent_reports_malformed_fixture(tmp_path):
    fixture = tmp_path / "diagnostics.json"
    fixture.write_text(
        '[{"salon":"B-204","codigo_pc":"PC-08","estado":"OK"}]',
        encoding="utf-8",
    )
    agent = DiagnosticsAgent(fixture)

    with pytest.raises(AgentError, match="no cumplen el contrato"):
        asyncio.run(agent.run(Location(salon="B-204", codigo_pc="PC-08")))


def test_coordinator_passes_typed_results_and_records_stage_timings():
    class Model:
        async def classify(self, request):
            return ModelCallResult[TicketClassification](
                result=TicketClassification(
                    categoria="hardware",
                    prioridad_sugerida=Priority.ALTA,
                    motivo="El equipo no enciende.",
                    afecta_varios_equipos=False,
                    bloquea_trabajo=True,
                    actividad_academica_en_curso=False,
                ),
                usage=ModelTokenUsage(prompt_tokens=80, response_tokens=20),
            )

        async def resolve(self, request, classification, documentation, diagnostics):
            assert isinstance(documentation, KnowledgeResult)
            assert isinstance(diagnostics, DiagnosticsResult)
            return ModelCallResult[ResolutionProposal](
                result=ResolutionProposal(
                    requiere_atencion_presencial=False,
                    motivo_presencial="",
                    respuesta_usuario="Sigue estos pasos de diagnóstico.",
                ),
                usage=ModelTokenUsage(prompt_tokens=140, response_tokens=35),
            )

    coordinator = CoordinatorAgent(
        Model(),
        KnowledgeAgent(ROOT / "backend" / "data" / "knowledge_base.json"),
        DiagnosticsAgent(ROOT / "backend" / "data" / "diagnostics.json"),
    )
    stages = []

    result = asyncio.run(
        coordinator.investigate(
            ticket(),
            trace_id="TR-test",
            stage_events=stages,
        )
    )

    assert isinstance(result.documentation, KnowledgeResult)
    assert isinstance(result.diagnostics, DiagnosticsResult)
    assert {stage.agente for stage in stages} == {
        "clasificacion",
        "documentacion",
        "diagnostico",
        "resolucion",
    }
    assert all(stage.trace_id == "TR-test" for stage in stages)
    assert all(stage.estado == "completado" for stage in stages)
    assert all(stage.duracion_ms >= 0 for stage in stages)
    assert next(stage for stage in stages if stage.agente == "clasificacion").prompt_tokens == 80
    assert next(stage for stage in stages if stage.agente == "resolucion").response_tokens == 35


def test_coordinator_runs_documentation_and_diagnostics_concurrently():
    both_started = asyncio.Event()
    started = 0

    async def wait_for_peer(result):
        nonlocal started
        started += 1
        if started == 2:
            both_started.set()
        await asyncio.wait_for(both_started.wait(), timeout=0.5)
        return result

    class Model:
        async def classify(self, request):
            return ModelCallResult[TicketClassification](
                result=TicketClassification(
                    categoria="software",
                    prioridad_sugerida=Priority.BAJA,
                    motivo="El simulador no abre.",
                    afecta_varios_equipos=False,
                    bloquea_trabajo=False,
                    actividad_academica_en_curso=False,
                )
            )

        async def resolve(self, request, classification, documentation, diagnostics):
            return ModelCallResult[ResolutionProposal](
                result=ResolutionProposal(
                    requiere_atencion_presencial=False,
                    motivo_presencial="",
                    respuesta_usuario="Reinicia el simulador e informa si persiste.",
                )
            )

    class WaitingKnowledgeAgent:
        async def run(self, request):
            return await wait_for_peer(
                KnowledgeResult(articulos=[], fuente="base_local_curada")
            )

    class WaitingDiagnosticsAgent:
        async def run(self, location, issue_text=None):
            return await wait_for_peer(
                DiagnosticsResult(
                    estado="SIN_DATOS",
                    resumen="No existe un fixture para esta ubicación.",
                    es_simulado=True,
                )
            )

    coordinator = CoordinatorAgent(
        Model(),
        WaitingKnowledgeAgent(),
        WaitingDiagnosticsAgent(),
    )

    result = asyncio.run(coordinator.investigate(ticket()))

    assert isinstance(result.documentation, KnowledgeResult)
    assert isinstance(result.diagnostics, DiagnosticsResult)


class FakeResponse:
    def __init__(
        self,
        text: str,
        usage: dict | None = None,
        grounding_metadata: dict | None = None,
    ):
        self.text = text
        self.usage = usage
        self.grounding_metadata = grounding_metadata

    def raise_for_status(self):
        return None

    def json(self):
        candidate = {"content": {"parts": [{"text": self.text}]}}
        if self.grounding_metadata is not None:
            candidate["groundingMetadata"] = self.grounding_metadata
        payload = {"candidates": [candidate]}
        if self.usage is not None:
            payload["usageMetadata"] = self.usage
        return payload


class FakeAsyncClient:
    def __init__(
        self,
        text: str,
        usage: dict | None = None,
        grounding_metadata: dict | None = None,
        **kwargs,
    ):
        self.response = FakeResponse(text, usage, grounding_metadata)
        self.request = None

    async def __aenter__(self):
        return self

    async def __aexit__(self, exc_type, exc_value, traceback):
        return None

    async def post(self, *args, **kwargs):
        self.request = kwargs.get("json")
        return self.response


def test_gemini_client_rejects_malformed_json(monkeypatch):
    monkeypatch.setattr(
        agents.httpx,
        "AsyncClient",
        lambda **kwargs: FakeAsyncClient("{"),
    )

    with pytest.raises(AgentError, match="JSON"):
        asyncio.run(GeminiClient("test-key", "test-model")._json("test prompt"))


def test_gemini_client_rejects_invalid_classification_contract(monkeypatch):
    monkeypatch.setattr(
        agents.httpx,
        "AsyncClient",
        lambda **kwargs: FakeAsyncClient("{}"),
    )

    with pytest.raises(AgentError, match="clasificación"):
        asyncio.run(GeminiClient("test-key", "test-model").classify(ticket()))


def test_gemini_client_records_provider_token_usage(monkeypatch):
    response = {
        "categoria": "hardware",
        "prioridad_sugerida": "ALTA",
        "motivo": "El equipo no enciende.",
        "afecta_varios_equipos": False,
        "bloquea_trabajo": True,
        "actividad_academica_en_curso": False,
    }
    monkeypatch.setattr(
        agents.httpx,
        "AsyncClient",
        lambda **kwargs: FakeAsyncClient(
            json.dumps(response),
            {
                "promptTokenCount": 150,
                "candidatesTokenCount": 42,
            },
        ),
    )

    result = asyncio.run(GeminiClient("test-key", "test-model").classify(ticket()))

    assert result.usage == ModelTokenUsage(prompt_tokens=150, response_tokens=42)


def test_resolution_uses_web_search_only_without_local_articles(monkeypatch):
    proposal = {
        "requiere_atencion_presencial": False,
        "motivo_presencial": "",
        "pasos_remotos": ["Prueba otro puerto USB."],
        "respuesta_usuario": "Prueba el puerto USB y confirma si responde.",
        "accion_sensible": False,
    }
    grounding_metadata = {
        "groundingChunks": [
            {"web": {"title": "Soporte oficial", "uri": "https://support.example.com"}}
        ],
        "searchEntryPoint": {"renderedContent": "<div>Search</div>"},
    }
    clients = []

    def make_client(**kwargs):
        client = FakeAsyncClient(
            json.dumps(proposal),
            grounding_metadata=grounding_metadata,
        )
        clients.append(client)
        return client

    monkeypatch.setattr(agents.httpx, "AsyncClient", make_client)
    client = GeminiClient("test-key", "test-model")
    classification = TicketClassification(
        categoria="hardware",
        prioridad_sugerida=Priority.BAJA,
        motivo="Un periférico no responde.",
        afecta_varios_equipos=False,
        bloquea_trabajo=False,
        actividad_academica_en_curso=False,
    )
    diagnostics = DiagnosticsResult(
        estado="SIN_DATOS",
        resumen="No hay diagnóstico disponible.",
        es_simulado=True,
    )
    local_guidance = KnowledgeResult(
        articulos=[
            {
                "id": "KB-1",
                "titulo": "Mouse no responde",
                "contenido": "Prueba otro puerto USB.",
            }
        ],
        fuente="base_local_curada",
    )

    asyncio.run(client.resolve(ticket(), classification, local_guidance, diagnostics))
    assert "tools" not in clients[0].request

    result = asyncio.run(
        client.resolve(
            ticket(),
            classification,
            KnowledgeResult(articulos=[], fuente="base_local_curada"),
            diagnostics,
        )
    )
    assert clients[1].request["tools"] == [{"google_search": {}}]
    assert result.result.fuentes_web[0].title == "Soporte oficial"
    assert result.result.search_entry_point == "<div>Search</div>"
