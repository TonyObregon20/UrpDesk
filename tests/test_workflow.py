import asyncio
import sqlite3
from datetime import timedelta
from pathlib import Path

from fastapi.testclient import TestClient

from backend.app.agents import CoordinatorAgent, DiagnosticsAgent, KnowledgeAgent
from backend.app.agents import AgentError
from backend.app.config import get_settings
from backend.app.database import Database
from backend.app.main import create_app
from backend.app.orchestrator import TicketOrchestrator
from backend.app.schemas import (
    ModelCallResult,
    ModelTokenUsage,
    Priority,
    ResolutionProposal,
    TicketClassification,
    WebSource,
)
from backend.app.time_utils import now_in_peru


class FakeLanguageModel:
    async def classify(self, ticket):
        return ModelCallResult[TicketClassification](
            result=TicketClassification(
                categoria="hardware_laboratorio",
                prioridad_sugerida=Priority.ALTA,
                motivo="Una PC no enciende durante una práctica.",
                afecta_varios_equipos=False,
                bloquea_trabajo=True,
                actividad_academica_en_curso=True,
            ),
            usage=ModelTokenUsage(prompt_tokens=10, response_tokens=5),
        )

    async def resolve(self, ticket, classification, documentation, diagnostics):
        return ModelCallResult[ResolutionProposal](
            result=ResolutionProposal(
                requiere_atencion_presencial=True,
                motivo_presencial="El equipo requiere inspección física.",
                pasos_remotos=["Confirmar si otras PCs del salón funcionan."],
                respuesta_usuario=(
                    "Prueba estos pasos. Si no resuelven el problema, "
                    "el tutor revisará la solicitud."
                ),
            ),
            usage=ModelTokenUsage(prompt_tokens=20, response_tokens=7),
        )


class BrokenLanguageModel:
    async def classify(self, ticket):
        raise AgentError("Gemini agotó el tiempo de espera.")

    async def resolve(self, ticket, classification, documentation, diagnostics):
        raise AssertionError("No debe ejecutarse el resolutor si falla la clasificación.")


class RemoteOnlyLanguageModel(FakeLanguageModel):
    async def resolve(self, ticket, classification, documentation, diagnostics):
        return ModelCallResult(
            result=ResolutionProposal(
                requiere_atencion_presencial=False,
                motivo_presencial="",
                pasos_remotos=["Revisar el cable."],
                respuesta_usuario="Prueba estas indicaciones.",
            )
        )


class NoRemoteStepsLanguageModel(FakeLanguageModel):
    async def resolve(self, ticket, classification, documentation, diagnostics):
        return ModelCallResult(
            result=ResolutionProposal(
                requiere_atencion_presencial=False,
                motivo_presencial="",
                pasos_remotos=[],
                respuesta_usuario="No hay una comprobación remota segura disponible.",
            )
        )


class SourceAwareLanguageModel(FakeLanguageModel):
    async def resolve(self, ticket, classification, documentation, diagnostics):
        web_sources = (
            []
            if documentation.articulos
            else [
                WebSource(
                    title="Guía técnica de ejemplo",
                    url="https://support.example.org/projector",
                )
            ]
        )
        return ModelCallResult[ResolutionProposal](
            result=ResolutionProposal(
                requiere_atencion_presencial=False,
                motivo_presencial="",
                pasos_remotos=["Revisar la conexión externa."],
                respuesta_usuario="Prueba estas instrucciones y confirma el resultado.",
                fuentes_web=web_sources,
            )
        )


def build_client(tmp_path: Path, settings=None) -> TestClient:
    data = Path(__file__).resolve().parents[1] / "backend" / "data"
    coordinator = CoordinatorAgent(
        FakeLanguageModel(),
        KnowledgeAgent(data / "knowledge_base.json"),
        DiagnosticsAgent(data / "diagnostics.json"),
    )
    orchestrator = TicketOrchestrator(
        Database(str(tmp_path / "test.db")), coordinator
    )
    return TestClient(create_app(orchestrator=orchestrator, settings=settings))


def build_client_with_model(
    tmp_path: Path,
    model,
    settings=None,
    investigation_timeout_seconds=60,
) -> TestClient:
    data = Path(__file__).resolve().parents[1] / "backend" / "data"
    coordinator = CoordinatorAgent(
        model,
        KnowledgeAgent(data / "knowledge_base.json"),
        DiagnosticsAgent(data / "diagnostics.json"),
    )
    orchestrator = TicketOrchestrator(
        Database(str(tmp_path / "test.db")),
        coordinator,
        investigation_timeout_seconds,
    )
    return TestClient(create_app(orchestrator=orchestrator, settings=settings))


def auth(token: str) -> dict[str, str]:
    return {"Authorization": f"Bearer {token}"}


def cookie_auth(response) -> dict[str, str]:
    cookies = response.cookies
    cookie_header = "; ".join(f"{name}={value}" for name, value in cookies.items())
    return {
        "Cookie": cookie_header,
        "X-CSRF-Token": cookies.get("urpdesk_csrf", ""),
    }


def test_ticket_requires_tutor_approval_and_is_assigned(tmp_path):
    client = build_client(tmp_path)
    frontend_build = Path(__file__).resolve().parents[1] / "frontend" / "dist"
    if frontend_build.is_dir():
        landing = client.get("/")
        assert landing.status_code == 200
        assert "Mesa de ayuda" in landing.text
        for asset in (frontend_build / "assets").iterdir():
            assert client.get(f"/assets/{asset.name}").status_code == 200
    assert client.get("/auth/config").json()["demo_login_enabled"] is True

    created = client.post(
        "/tickets",
        headers=auth("student-demo-token"),
        json={
            "solicitante_id": "STU-DEMO",
            "ubicacion": {
                "edificio": "Pabellon B",
                "salon": "B-204",
                "codigo_pc": "PC-08",
            },
            "asunto": "La PC no enciende",
            "descripcion": "La PC-08 no enciende durante la practica de redes.",
        },
    )
    assert created.status_code == 201
    ticket = created.json()
    assert ticket["prioridad"] == "ALTA"
    assert ticket["estado"] == "ESPERANDO_USUARIO"
    assert ticket["requiere_atencion_presencial"] is False
    assert ticket["solicitante_nombre"]
    mine = client.get("/tickets/mine", headers=auth("student-demo-token"))
    assert [item["ticket_id"] for item in mine.json()] == [ticket["ticket_id"]]

    tasks_before = client.get(
        "/intern/tasks", headers=auth("intern-018-demo-token")
    )
    assert tasks_before.json() == []

    feedback = client.post(
        f"/tickets/{ticket['ticket_id']}/feedback",
        headers=auth("student-demo-token"),
        json={"solucionado": False},
    )
    assert feedback.status_code == 200
    assert feedback.json()["estado"] == "PENDIENTE_APROBACION_TUTOR"
    assert feedback.json()["requiere_atencion_presencial"] is True
    pending = client.get("/tutors/pending", headers=auth("tutor-demo-token"))
    assert pending.status_code == 200
    assert pending.json()[0]["analisis"]["diagnostico"]["es_simulado"] is True
    assert pending.json()[0]["solicitante_nombre"] == ticket["solicitante_nombre"]
    assert pending.json()[0]["creado_en"] == ticket["creado_en"]

    approved = client.post(
        f"/tickets/{ticket['ticket_id']}/tutor-decision",
        headers=auth("tutor-demo-token"),
        json={"aprobar_visita": True, "practicante_id": "PRAC-018"},
    )
    assert approved.status_code == 200
    assert approved.json()["estado"] == "PENDIENTE_PRACTICANTE"
    assert "aprobó la visita" in approved.json()["respuesta"]

    tasks_after = client.get(
        "/intern/tasks", headers=auth("intern-018-demo-token")
    )
    assert len(tasks_after.json()) == 1
    assert tasks_after.json()[0]["ubicacion"]["salon"] == "B-204"

    completed = client.post(
        f"/intern/tasks/{ticket['ticket_id']}/complete",
        headers=auth("intern-018-demo-token"),
        json={"nota": "Se conectó el cable de poder y se verificó el encendido."},
    )
    assert completed.status_code == 200
    assert completed.json()["estado"] == "RESUELTO"
    assert completed.json()["respuesta"] == (
        "La atención del practicante se registró como resuelta."
    )
    assert client.get(
        "/intern/tasks", headers=auth("intern-018-demo-token")
    ).json() == []
    resolved_tasks = client.get(
        "/intern/tasks/resolved", headers=auth("intern-018-demo-token")
    )
    assert resolved_tasks.status_code == 200
    assert len(resolved_tasks.json()) == 1
    assert resolved_tasks.json()[0]["ticket_id"] == ticket["ticket_id"]
    assert resolved_tasks.json()[0]["nota_resolucion"] == (
        "Se conectó el cable de poder y se verificó el encendido."
    )
    assert resolved_tasks.json()[0]["fecha_resolucion"]
    events = client.get(
        f"/tickets/{ticket['ticket_id']}/events",
        headers=auth("tutor-demo-token"),
    ).json()
    agent_events = [event for event in events if event["tipo"] == "ETAPA_AGENTE"]
    assert {event["actor_id"] for event in agent_events} == {
        "clasificacion",
        "documentacion",
        "diagnostico",
        "resolucion",
    }
    assert all(event["detalle"]["trace_id"] == ticket["trace_id"] for event in agent_events)
    assert all(event["detalle"]["estado"] == "completado" for event in agent_events)
    assert all(event["detalle"]["duracion_ms"] >= 0 for event in agent_events)
    classification_event = next(
        event for event in agent_events
        if event["actor_id"] == "clasificacion"
    )
    assert classification_event["detalle"]["prompt_tokens"] == 10
    assert classification_event["detalle"]["response_tokens"] == 5
    completed_report = client.get(
        "/reports/tickets.csv?estado=RESUELTO&modalidad=practicante",
        headers=auth("tutor-demo-token"),
    )
    assert completed_report.status_code == 200
    assert ticket["ticket_id"] in completed_report.text
    assert "Atención por practicante" in completed_report.text
    assert "Se conectó el cable de poder" in completed_report.text
    completed_event = next(
        event for event in events if event["tipo"] == "INVESTIGACION_COMPLETADA"
    )
    assert completed_event["detalle"]["duracion_investigacion_ms"] >= 0


def test_rejected_visit_shows_suggested_guidance_to_student(tmp_path):
    client = build_client(tmp_path)
    created = client.post(
        "/tickets",
        headers=auth("student-demo-token"),
        json={
            "solicitante_id": "STU-DEMO",
            "asunto": "La PC no enciende",
            "descripcion": "La PC-08 no enciende durante la practica de redes.",
        },
    )
    ticket_id = created.json()["ticket_id"]
    feedback = client.post(
        f"/tickets/{ticket_id}/feedback",
        headers=auth("student-demo-token"),
        json={"solucionado": False},
    )
    assert feedback.status_code == 200
    assert feedback.json()["estado"] == "PENDIENTE_APROBACION_TUTOR"

    rejected = client.post(
        f"/tickets/{ticket_id}/tutor-decision",
        headers=auth("tutor-demo-token"),
        json={"aprobar_visita": False},
    )
    assert rejected.status_code == 200
    assert rejected.json()["estado"] == "ESCALADO"
    assert "soporte manual" in rejected.json()["respuesta"]

    student_ticket = client.get(
        "/tickets/mine", headers=auth("student-demo-token")
    ).json()[0]
    assert student_ticket["orientacion_sugerida"] == (
        "Prueba estos pasos. Si no resuelven el problema, "
        "el tutor revisará la solicitud."
    )
    assert student_ticket["pasos_sugeridos"] == [
        "Confirmar si otras PCs del salón funcionan."
    ]


def test_unresolved_remote_guidance_is_sent_to_tutor_for_assignment(tmp_path):
    client = build_client_with_model(tmp_path, RemoteOnlyLanguageModel())
    created = client.post(
        "/tickets",
        headers=auth("student-demo-token"),
        json={
            "solicitante_id": "STU-DEMO",
            "asunto": "El simulador tarda en iniciar",
            "descripcion": "El simulador tarda en cargar durante la práctica.",
        },
    )
    ticket_id = created.json()["ticket_id"]
    assert created.json()["estado"] == "ESPERANDO_USUARIO"

    feedback = client.post(
        f"/tickets/{ticket_id}/feedback",
        headers=auth("student-demo-token"),
        json={"solucionado": False},
    )
    assert feedback.status_code == 200
    assert feedback.json()["estado"] == "PENDIENTE_APROBACION_TUTOR"
    assert feedback.json()["prioridad"] == "ALTA"

    pending = client.get("/tutors/pending", headers=auth("tutor-demo-token"))
    assert [ticket["ticket_id"] for ticket in pending.json()] == [ticket_id]
    assigned = client.post(
        f"/tickets/{ticket_id}/tutor-decision",
        headers=auth("tutor-demo-token"),
        json={"aprobar_visita": True, "practicante_id": "PRAC-018"},
    )
    assert assigned.status_code == 200
    assert assigned.json()["estado"] == "PENDIENTE_PRACTICANTE"


def test_student_can_confirm_remote_resolution_and_cannot_repeat_feedback(tmp_path):
    client = build_client_with_model(tmp_path, RemoteOnlyLanguageModel())
    created = client.post(
        "/tickets",
        headers=auth("student-demo-token"),
        json={
            "solicitante_id": "STU-DEMO",
            "asunto": "El simulador tarda en iniciar",
            "descripcion": "El simulador tarda en cargar durante la práctica.",
        },
    )
    ticket_id = created.json()["ticket_id"]

    feedback = client.post(
        f"/tickets/{ticket_id}/feedback",
        headers=auth("student-demo-token"),
        json={"solucionado": True},
    )
    assert feedback.status_code == 200
    assert feedback.json()["estado"] == "RESUELTO"

    repeated = client.post(
        f"/tickets/{ticket_id}/feedback",
        headers=auth("student-demo-token"),
        json={"solucionado": False},
    )
    assert repeated.status_code == 409


def test_missing_web_citations_require_tutor_review(tmp_path):
    client = build_client_with_model(tmp_path, RemoteOnlyLanguageModel())
    response = client.post(
        "/tickets",
        headers=auth("student-demo-token"),
        json={
            "solicitante_id": "STU-DEMO",
            "asunto": "La impresora imprime hojas vacías",
            "descripcion": "La impresora del laboratorio no imprime el documento.",
        },
    )

    assert response.status_code == 201
    assert response.json()["estado"] == "PENDIENTE_APROBACION_TUTOR"
    assert "fuente web verificable" in response.json()["motivo_revision"]
    assert "El tutor revisará" in response.json()["respuesta"]


def test_ticket_without_safe_remote_steps_goes_to_tutor(tmp_path):
    client = build_client_with_model(tmp_path, NoRemoteStepsLanguageModel())
    response = client.post(
        "/tickets",
        headers=auth("student-demo-token"),
        json={
            "solicitante_id": "STU-DEMO",
            "asunto": "Monitor sin imagen",
            "descripcion": "El monitor del laboratorio no muestra imagen.",
        },
    )

    assert response.status_code == 201
    assert response.json()["estado"] == "PENDIENTE_APROBACION_TUTOR"
    assert "pasos remotos" in response.json()["motivo_revision"]
    assert "El tutor revisará" in response.json()["respuesta"]


def test_student_cannot_approve_or_view_another_users_ticket(tmp_path):
    client = build_client(tmp_path)
    created = client.post(
        "/tickets",
        headers=auth("student-demo-token"),
        json={
            "solicitante_id": "STU-DEMO",
            "asunto": "No enciende la PC del laboratorio",
            "descripcion": "La PC no enciende durante la practica de hoy.",
        },
    )
    ticket_id = created.json()["ticket_id"]
    denied = client.post(
        f"/tickets/{ticket_id}/tutor-decision",
        headers=auth("student-demo-token"),
        json={"aprobar_visita": True, "practicante_id": "PRAC-018"},
    )
    assert denied.status_code == 403

    hidden = client.get(
        f"/tickets/{ticket_id}",
        headers={"Authorization": "Bearer student-other-token"},
    )
    assert hidden.status_code == 401


def test_tutor_creates_accounts_and_dynamic_users_can_login(tmp_path):
    client = build_client(tmp_path)
    tutor_headers = auth("tutor-demo-token")
    student = client.post(
        "/users",
        headers=tutor_headers,
        json={
            "username": "maria.urp",
            "nombre": "María Pérez",
            "role": "student",
            "password": "clave-segura-123",
        },
    )
    intern = client.post(
        "/users",
        headers=tutor_headers,
        json={
            "username": "practicante01",
            "nombre": "Luis Torres",
            "role": "intern",
            "password": "otra-clave-segura",
        },
    )
    assert student.status_code == 201
    assert intern.status_code == 201
    assert "password" not in student.json()
    listed_interns = client.get("/interns", headers=tutor_headers)
    assert [item["id"] for item in listed_interns.json()] == [intern.json()["id"]]

    duplicate = client.post(
        "/users",
        headers=tutor_headers,
        json={
            "username": "MARIA.URP",
            "nombre": "Otra persona",
            "role": "student",
            "password": "clave-segura-456",
        },
    )
    assert duplicate.status_code == 409

    student_login = client.post(
        "/auth/login",
        json={"username": "MARIA.URP", "password": "clave-segura-123"},
    )
    assert student_login.status_code == 200
    student_data = student_login.json()
    assert student_data["actor_id"] == student.json()["id"]
    assert student_data["role"] == "student"
    student_headers = cookie_auth(student_login)
    assert client.get("/users", headers=student_headers).status_code == 403

    created = client.post(
        "/tickets",
        headers=student_headers,
        json={
            "solicitante_id": student_data["actor_id"],
            "asunto": "La PC no enciende",
            "descripcion": "La PC del laboratorio no enciende durante la práctica.",
        },
    )
    assert created.status_code == 201
    feedback = client.post(
        f"/tickets/{created.json()['ticket_id']}/feedback",
        headers=student_headers,
        json={"solucionado": False},
    )
    assert feedback.status_code == 200
    assert feedback.json()["estado"] == "PENDIENTE_APROBACION_TUTOR"
    assigned = client.post(
        f"/tickets/{created.json()['ticket_id']}/tutor-decision",
        headers=tutor_headers,
        json={"aprobar_visita": True, "practicante_id": intern.json()["id"]},
    )
    assert assigned.status_code == 200

    intern_login = client.post(
        "/auth/login",
        json={"username": "practicante01", "password": "otra-clave-segura"},
    )
    assert intern_login.status_code == 200
    intern_headers = cookie_auth(intern_login)
    tasks = client.get("/intern/tasks", headers=intern_headers)
    assert [task["ticket_id"] for task in tasks.json()] == [
        created.json()["ticket_id"]
    ]
    assert client.post("/auth/logout", headers=intern_headers).status_code == 204
    assert client.get("/intern/tasks", headers=intern_headers).status_code == 401

    connection = sqlite3.connect(tmp_path / "test.db")
    try:
        stored_password = connection.execute(
            "SELECT password_hash FROM users WHERE username='maria.urp'"
        ).fetchone()[0]
    finally:
        connection.close()
    assert stored_password != "clave-segura-123"


def test_browser_session_survives_reload_and_requires_csrf_for_writes(tmp_path):
    client = build_client(tmp_path)
    tutor_headers = auth("tutor-demo-token")
    client.post(
        "/users",
        headers=tutor_headers,
        json={
            "username": "recarga.usuario",
            "nombre": "Usuario Recarga",
            "role": "student",
            "password": "contraseña-recarga-01",
        },
    )
    login = client.post(
        "/auth/login",
        json={"username": "recarga.usuario", "password": "contraseña-recarga-01"},
    )
    assert login.status_code == 200
    assert "access_token" not in login.json()
    assert login.cookies.get("urpdesk_session")
    assert login.cookies.get("urpdesk_csrf")
    assert "httponly" in login.headers["set-cookie"].lower()

    refreshed_session = client.get("/auth/session")
    assert refreshed_session.status_code == 200
    assert refreshed_session.json()["actor_id"] == login.json()["actor_id"]
    assert refreshed_session.json()["csrf_token"] == login.json()["csrf_token"]

    cookie_header = "; ".join(
        f"{name}={value}" for name, value in login.cookies.items()
    )
    denied = client.post(
        "/auth/logout",
        headers={"Cookie": cookie_header},
    )
    assert denied.status_code == 403
    assert client.get("/tickets/mine").status_code == 200

    authenticated = cookie_auth(login)
    assert client.post("/auth/logout", headers=authenticated).status_code == 204
    assert client.get("/auth/session").json()["authenticated"] is False


def test_tutor_can_reset_passwords_deactivate_users_and_export_reports(tmp_path):
    client = build_client(tmp_path)
    demo_tutor = auth("tutor-demo-token")
    tutor = client.post(
        "/users",
        headers=demo_tutor,
        json={
            "username": "tutor.reportes",
            "nombre": "Tutor Reportes",
            "role": "tutor",
            "password": "contraseña-tutor-01",
        },
    ).json()
    student = client.post(
        "/users",
        headers=demo_tutor,
        json={
            "username": "alumna.reportes",
            "nombre": "Alumna Reportes",
            "role": "student",
            "password": "contraseña-alumna-01",
        },
    ).json()
    intern = client.post(
        "/users",
        headers=demo_tutor,
        json={
            "username": "intern.reportes",
            "nombre": "Practicante Reportes",
            "role": "intern",
            "password": "contraseña-intern-01",
        },
    ).json()
    tutor_login = client.post(
        "/auth/login",
        json={"username": tutor["username"], "password": "contraseña-tutor-01"},
    )
    tutor_headers = cookie_auth(tutor_login)
    student_login = client.post(
        "/auth/login",
        json={"username": student["username"], "password": "contraseña-alumna-01"},
    )
    student_headers = cookie_auth(student_login)
    intern_login = client.post(
        "/auth/login",
        json={"username": intern["username"], "password": "contraseña-intern-01"},
    )
    intern_headers = cookie_auth(intern_login)

    created = client.post(
        "/tickets",
        headers=student_headers,
        json={
            "solicitante_id": student["id"],
            "asunto": "=SUM(1,1)",
            "descripcion": "La computadora no enciende en el laboratorio.",
        },
    )
    ticket_id = created.json()["ticket_id"]
    feedback = client.post(
        f"/tickets/{ticket_id}/feedback",
        headers=student_headers,
        json={"solucionado": False},
    )
    assert feedback.status_code == 200
    assert feedback.json()["estado"] == "PENDIENTE_APROBACION_TUTOR"
    student_notifications = client.get(
        "/notifications", headers=student_headers
    ).json()
    tutor_notifications = client.get(
        "/notifications", headers=tutor_headers
    ).json()
    assert student_notifications["unread_count"] == 2
    assert tutor_notifications["unread_count"] == 1
    notification_id = student_notifications["items"][0]["id"]
    assert client.post(
        f"/notifications/{notification_id}/read", headers=intern_headers
    ).status_code == 404
    for notification in student_notifications["items"]:
        assert client.post(
            f"/notifications/{notification['id']}/read", headers=student_headers
        ).status_code == 204
    assert client.get(
        "/notifications", headers=student_headers
    ).json()["unread_count"] == 0

    assigned = client.post(
        f"/tickets/{ticket_id}/tutor-decision",
        headers=tutor_headers,
        json={"aprobar_visita": True, "practicante_id": intern["id"]},
    )
    assert assigned.status_code == 200
    assert client.get("/notifications", headers=intern_headers).json()["unread_count"] == 1
    report = client.get(
        "/reports/tickets.csv?estado=PENDIENTE_PRACTICANTE",
        headers=tutor_headers,
    )
    assert report.status_code == 200
    assert "'=SUM(1,1)" in report.text
    created_date = created.json()["creado_en"][:10]
    date_report = client.get(
        f"/reports/tickets.csv?desde={created_date}&hasta={created_date}",
        headers=tutor_headers,
    )
    assert ticket_id in date_report.text
    assert client.get("/reports/tickets.csv", headers=student_headers).status_code == 403
    invalid_report = client.get(
        "/reports/tickets.csv?desde=2026-12-10&hasta=2026-12-01",
        headers=tutor_headers,
    )
    assert invalid_report.status_code == 422

    assert client.patch(
        f"/users/{intern['id']}/status",
        headers=tutor_headers,
        json={"activo": False},
    ).status_code == 409
    reset = client.post(
        f"/users/{intern['id']}/reset-password",
        headers=tutor_headers,
        json={"password": "contraseña-intern-02"},
    )
    assert reset.status_code == 204
    assert client.get("/intern/tasks", headers=intern_headers).status_code == 401
    assert client.post(
        "/auth/login",
        json={"username": intern["username"], "password": "contraseña-intern-01"},
    ).status_code == 401
    intern_login = client.post(
        "/auth/login",
        json={"username": intern["username"], "password": "contraseña-intern-02"},
    )
    intern_headers = cookie_auth(intern_login)
    completed = client.post(
        f"/intern/tasks/{ticket_id}/complete",
        headers=intern_headers,
        json={"nota": "Se revisó el equipo y quedó operativo."},
    )
    assert completed.status_code == 200
    resolved_report = client.get(
        "/reports/tickets.csv?estado=RESUELTO&modalidad=practicante",
        headers=tutor_headers,
    )
    assert resolved_report.status_code == 200
    assert "Alumna Reportes" in resolved_report.text
    assert "fecha_resolucion" in resolved_report.text
    assert "Se revisó el equipo y quedó operativo." in resolved_report.text

    deactivated = client.patch(
        f"/users/{intern['id']}/status",
        headers=tutor_headers,
        json={"activo": False},
    )
    assert deactivated.status_code == 200
    assert client.get("/intern/tasks", headers=intern_headers).status_code == 401
    assert client.post(
        "/auth/login",
        json={"username": intern["username"], "password": "contraseña-intern-02"},
    ).status_code == 401
    assert client.patch(
        f"/users/{intern['id']}/status",
        headers=tutor_headers,
        json={"activo": True},
    ).json()["activo"] is True
    assert client.patch(
        f"/users/{tutor['id']}/status",
        headers=tutor_headers,
        json={"activo": False},
    ).status_code == 409

    expired_login = client.post(
        "/auth/login",
        json={"username": student["username"], "password": "contraseña-alumna-01"},
    )
    connection = sqlite3.connect(tmp_path / "test.db")
    try:
        connection.execute(
            "UPDATE sessions SET expires_at=? WHERE user_id=?",
            (
                (now_in_peru() - timedelta(minutes=1)).isoformat(),
                student["id"],
            ),
        )
        connection.commit()
    finally:
        connection.close()
    assert client.get("/tickets/mine", headers=cookie_auth(expired_login)).status_code == 401


def test_production_uses_bootstrap_user_and_disables_demo_tokens(tmp_path, monkeypatch):
    monkeypatch.setenv("APP_ENV", "production")
    monkeypatch.setenv("INITIAL_TUTOR_USERNAME", "initial.admin")
    monkeypatch.setenv("INITIAL_TUTOR_PASSWORD", "production-admin-password")
    monkeypatch.setenv("INITIAL_TUTOR_NAME", "Administrador inicial")
    client = build_client(tmp_path, settings=get_settings())

    assert client.get("/users", headers=auth("tutor-demo-token")).status_code == 401
    login = client.post(
        "/auth/login",
        json={
            "username": "initial.admin",
            "password": "production-admin-password",
        },
    )
    assert login.status_code == 200
    assert login.json()["role"] == "tutor"
    assert client.get("/users", headers=cookie_auth(login)).status_code == 200
    assert client.get("/auth/config").json()["demo_login_enabled"] is False


def test_priority_policy_escalates_multiple_devices_to_critical():
    from backend.app.policy import (
        determine_priority,
        requires_physical_inspection,
        requires_sensitive_review,
    )

    classification = TicketClassification(
        categoria="red",
        prioridad_sugerida=Priority.BAJA,
        motivo="Varias PCs no tienen conexión.",
        afecta_varios_equipos=True,
        bloquea_trabajo=True,
        actividad_academica_en_curso=True,
    )
    priority, reason = determine_priority(classification)
    assert priority == Priority.CRITICA
    assert "varios equipos" in reason
    assert not requires_physical_inspection("La PC no enciende.")
    assert not requires_physical_inspection("El simulador no abre.")
    assert requires_physical_inspection("Sale humo de la PC.")
    assert requires_sensitive_review("Necesito desbloquear cuenta.")
    assert not requires_sensitive_review("El simulador no abre.")


def test_ai_failure_queues_ticket_for_tutor_and_recovers_old_failures(tmp_path):
    client = build_client_with_model(tmp_path, BrokenLanguageModel())
    response = client.post(
        "/tickets",
        headers=auth("student-demo-token"),
        json={
            "solicitante_id": "STU-DEMO",
            "asunto": "Problema con la computadora",
            "descripcion": "La computadora no enciende en el laboratorio.",
        },
    )
    assert response.status_code == 201
    assert response.json()["estado"] == "PENDIENTE_APROBACION_TUTOR"
    assert "Gemini agotó" in response.json()["error_procesamiento"]
    assert "Fue enviado al tutor" in response.json()["respuesta"]
    events = client.get(
        f"/tickets/{response.json()['ticket_id']}/events",
        headers=auth("tutor-demo-token"),
    ).json()
    failed_stages = [
        event for event in events
        if event["tipo"] == "ETAPA_AGENTE" and event["detalle"]["estado"] == "fallido"
    ]
    assert len(failed_stages) == 1
    assert failed_stages[0]["actor_id"] == "clasificacion"
    pending = client.get(
        "/tutors/pending",
        headers=auth("tutor-demo-token"),
    ).json()
    assert len(pending) == 1
    assert pending[0]["ticket_id"] == response.json()["ticket_id"]
    assert "Gemini agotó" in pending[0]["error_procesamiento"]

    database_path = tmp_path / "test.db"
    with sqlite3.connect(database_path) as connection:
        connection.execute(
            "UPDATE tickets SET estado='ESCALADO', respuesta=NULL WHERE ticket_id=?",
            (response.json()["ticket_id"],),
        )
    Database(str(database_path))
    recovered = client.get(
        f"/tickets/{response.json()['ticket_id']}",
        headers=auth("student-demo-token"),
    ).json()
    assert recovered["estado"] == "PENDIENTE_APROBACION_TUTOR"
    assert "Fue enviado al tutor" in recovered["respuesta"]


def test_report_filters_remote_resolutions_by_local_or_web_source(tmp_path):
    client = build_client_with_model(tmp_path, SourceAwareLanguageModel())
    ticket_headers = auth("student-demo-token")
    tutor_headers = auth("tutor-demo-token")

    local_ticket = client.post(
        "/tickets",
        headers=ticket_headers,
        json={
            "solicitante_id": "STU-DEMO",
            "asunto": "Mouse USB no responde",
            "descripcion": "El mouse USB no responde en el laboratorio.",
        },
    ).json()
    internet_ticket = client.post(
        "/tickets",
        headers=ticket_headers,
        json={
            "solicitante_id": "STU-DEMO",
            "asunto": "Proyector parpadea",
            "descripcion": "El proyector parpadea y pierde color al iniciar.",
        },
    ).json()
    assert local_ticket["estado"] == "ESPERANDO_USUARIO"
    assert local_ticket["fuentes_locales"]
    assert internet_ticket["estado"] == "ESPERANDO_USUARIO"
    assert internet_ticket["fuentes_web"]

    for ticket in (local_ticket, internet_ticket):
        feedback = client.post(
            f"/tickets/{ticket['ticket_id']}/feedback",
            headers=ticket_headers,
            json={"solucionado": True},
        )
        assert feedback.status_code == 200
        assert feedback.json()["estado"] == "RESUELTO"

    local_report = client.get(
        "/reports/tickets.csv?estado=RESUELTO&origen=local&modalidad=remoto",
        headers=tutor_headers,
    )
    assert local_report.status_code == 200
    assert local_ticket["ticket_id"] in local_report.text
    assert internet_ticket["ticket_id"] not in local_report.text
    assert "Remoto con instrucciones" in local_report.text
    assert local_ticket["solicitante_nombre"] in local_report.text

    internet_report = client.get(
        "/reports/tickets.csv?estado=RESUELTO&origen=internet&modalidad=remoto",
        headers=tutor_headers,
    )
    assert internet_report.status_code == 200
    assert internet_ticket["ticket_id"] in internet_report.text
    assert local_ticket["ticket_id"] not in internet_report.text


def test_investigation_deadline_escalates_ticket_and_records_timeout(tmp_path):
    class SlowLanguageModel(FakeLanguageModel):
        async def classify(self, ticket):
            await asyncio.sleep(1.1)
            return await super().classify(ticket)

    client = build_client_with_model(
        tmp_path,
        SlowLanguageModel(),
        investigation_timeout_seconds=1,
    )

    response = client.post(
        "/tickets",
        headers=auth("student-demo-token"),
        json={
            "solicitante_id": "STU-DEMO",
            "asunto": "Problema con la computadora",
            "descripcion": "La computadora no enciende en el laboratorio.",
        },
    )

    assert response.status_code == 201
    assert response.json()["estado"] == "PENDIENTE_APROBACION_TUTOR"
    assert "superó el límite de 1 segundo" in response.json()["error_procesamiento"]
    events = client.get(
        f"/tickets/{response.json()['ticket_id']}/events",
        headers=auth("tutor-demo-token"),
    ).json()
    failed_stage = next(
        event for event in events
        if event["tipo"] == "ETAPA_AGENTE" and event["actor_id"] == "clasificacion"
    )
    assert failed_stage["detalle"]["estado"] == "fallido"
    failure_event = next(
        event for event in events if event["tipo"] == "FALLO_DE_AGENTE"
    )
    assert failure_event["detalle"]["duracion_investigacion_ms"] >= 0


def test_dangerous_physical_damage_requires_tutor_even_if_ai_suggests_steps(tmp_path):
    client = build_client_with_model(tmp_path, RemoteOnlyLanguageModel())
    response = client.post(
        "/tickets",
        headers=auth("student-demo-token"),
        json={
            "solicitante_id": "STU-DEMO",
            "ubicacion": {"salon": "B-204", "codigo_pc": "PC-08"},
            "asunto": "El monitor está roto y huele a quemado",
            "descripcion": (
                "El monitor está roto y sale olor a quemado durante la práctica."
            ),
        },
    )
    assert response.status_code == 201
    assert response.json()["estado"] == "PENDIENTE_APROBACION_TUTOR"
    assert response.json()["requiere_atencion_presencial"] is True
    assert "falla física" in response.json()["motivo_revision"]


def test_report_includes_tickets_on_selected_local_date(tmp_path):
    client = build_client(tmp_path)
    ticket = client.post(
        "/tickets",
        headers=auth("student-demo-token"),
        json={
            "solicitante_id": "STU-DEMO",
            "asunto": "Ticket creado al final del día local",
            "descripcion": "Prueba de filtro de fecha en zona horaria local.",
        },
    ).json()
    assert ticket["creado_en"].endswith("-05:00")
    database = client.app.state.orchestrator.database
    with database.connect() as connection:
        connection.execute(
            "UPDATE tickets SET creado_en=?, actualizado_en=? WHERE ticket_id=?",
            (
                "2026-12-07T02:04:19.316738+00:00",
                "2026-12-07T02:04:19.316738+00:00",
                ticket["ticket_id"],
            ),
        )
        connection.execute(
            "UPDATE ticket_events SET creado_en=? WHERE ticket_id=?",
            ("2026-12-07T02:04:19.316738+00:00", ticket["ticket_id"]),
        )

    Database(str(tmp_path / "test.db"))
    with database.connect() as connection:
        normalized_ticket = connection.execute(
            "SELECT creado_en FROM tickets WHERE ticket_id=?",
            (ticket["ticket_id"],),
        ).fetchone()
        normalized_event = connection.execute(
            "SELECT creado_en FROM ticket_events WHERE ticket_id=? LIMIT 1",
            (ticket["ticket_id"],),
        ).fetchone()
    assert normalized_ticket["creado_en"] == "2026-12-06T21:04:19.316738-05:00"
    assert normalized_event["creado_en"] == "2026-12-06T21:04:19.316738-05:00"

    report = client.get(
        "/reports/tickets.csv?desde=2026-12-06&hasta=2026-12-06",
        headers=auth("tutor-demo-token"),
    )
    assert report.status_code == 200
    assert ticket["ticket_id"] in report.text


def test_intern_escalation_returns_to_tutor_for_final_resolution(tmp_path):
    client = build_client(tmp_path)
    ticket = client.post(
        "/tickets",
        headers=auth("student-demo-token"),
        json={
            "solicitante_id": "STU-DEMO",
            "asunto": "Equipo sigue sin funcionar",
            "descripcion": "El equipo no enciende y requiere una revisión.",
        },
    ).json()
    ticket_id = ticket["ticket_id"]
    feedback = client.post(
        f"/tickets/{ticket_id}/feedback",
        headers=auth("student-demo-token"),
        json={"solucionado": False},
    )
    assert feedback.status_code == 200
    assigned = client.post(
        f"/tickets/{ticket_id}/tutor-decision",
        headers=auth("tutor-demo-token"),
        json={"aprobar_visita": True, "practicante_id": "PRAC-018"},
    )
    assert assigned.status_code == 200

    escalated = client.post(
        f"/intern/tasks/{ticket_id}/complete",
        headers=auth("intern-018-demo-token"),
        json={"nota": "No se pudo reparar durante la atención.", "escalar": True},
    )
    assert escalated.status_code == 200
    assert escalated.json()["estado"] == "PENDIENTE_APROBACION_TUTOR"
    assert escalated.json()["asignado_a"] == "PRAC-018"
    assert ticket_id not in [
        task["ticket_id"]
        for task in client.get(
            "/intern/tasks", headers=auth("intern-018-demo-token")
        ).json()
    ]

    pending = client.get(
        "/tutors/pending", headers=auth("tutor-demo-token")
    ).json()
    review = next(item for item in pending if item["ticket_id"] == ticket_id)
    assert review["nota_escalamiento"] == "No se pudo reparar durante la atención."
    reassignment = client.post(
        f"/tickets/{ticket_id}/tutor-decision",
        headers=auth("tutor-demo-token"),
        json={"aprobar_visita": True, "practicante_id": "PRAC-019"},
    )
    assert reassignment.status_code == 409

    resolved = client.post(
        f"/tickets/{ticket_id}/tutor-resolve-escalation",
        headers=auth("tutor-demo-token"),
        json={"nota": "Se corrigió la conexión eléctrica del equipo."},
    )
    assert resolved.status_code == 200
    assert resolved.json()["estado"] == "RESUELTO"
    assert resolved.json()["asignado_a"] == "PRAC-018"
    report = client.get(
        "/reports/tickets.csv?estado=RESUELTO",
        headers=auth("tutor-demo-token"),
    )
    assert ticket_id in report.text
    assert "Cierre por tutor tras escalamiento" in report.text
    assert "Se corrigió la conexión eléctrica del equipo." in report.text
    events = client.get(
        f"/tickets/{ticket_id}/events", headers=auth("tutor-demo-token")
    ).json()
    assert any(event["tipo"] == "TUTOR_RESOLVIO_ESCALAMIENTO" for event in events)
    assert all(item["ticket_id"] != ticket_id for item in client.get(
        "/tutors/pending", headers=auth("tutor-demo-token")
    ).json())
