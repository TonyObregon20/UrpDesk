import csv
import hashlib
import io
import json
import secrets
import uuid
from datetime import date, datetime, time, timedelta

from fastapi import Depends, FastAPI, HTTPException, Query, Request
from fastapi.responses import Response
from fastapi.staticfiles import StaticFiles
from pydantic import ValidationError

from backend.app.agents import (
    CoordinatorAgent,
    DiagnosticsAgent,
    GeminiClient,
    KnowledgeAgent,
)
from backend.app.auth import (
    Actor,
    CSRF_COOKIE,
    SESSION_COOKIE,
    actor_dependency,
    bearer,
    hash_password,
    require_role,
    verify_password,
)
from backend.app.config import ROOT_DIR, Settings, get_settings
from backend.app.database import Database
from backend.app.orchestrator import TicketOrchestrator
from backend.app.schemas import (
    DemoLoginRequest,
    EventView,
    InternResolvedTaskView,
    InternUpdate,
    LoginRequest,
    PasswordReset,
    ResolutionFeedback,
    TicketCreate,
    TicketView,
    TutorDecision,
    TutorEscalationResolution,
    TutorReviewView,
    UserCreate,
    UserStatusUpdate,
)
from backend.app.time_utils import PERU_TIMEZONE, now_in_peru, now_in_peru_iso


def create_app(
    orchestrator: TicketOrchestrator | None = None,
    database_path: str | None = None,
    settings: Settings | None = None,
) -> FastAPI:
    settings = settings or get_settings()
    if orchestrator is None:
        database = Database(database_path or settings.database_url)
        data_dir = ROOT_DIR / "backend" / "data"
        coordinator = CoordinatorAgent(
            llm=GeminiClient(settings.gemini_api_key, settings.gemini_model),
            knowledge_agent=KnowledgeAgent(data_dir / "knowledge_base.json"),
            diagnostics_agent=DiagnosticsAgent(data_dir / "diagnostics.json"),
        )
        orchestrator = TicketOrchestrator(
            database,
            coordinator,
            settings.agent_investigation_timeout_seconds,
        )
    else:
        database = orchestrator.database
    _ensure_bootstrap_tutor(database, settings)

    app = FastAPI(
        title="Mesa de Ayuda Universitaria",
        description=(
            "MVP de soporte técnico con agentes IA, aprobación del tutor "
            "y asignación de tareas presenciales."
        ),
        version="0.1.0",
    )
    app.state.orchestrator = orchestrator
    get_actor = actor_dependency(settings, database)

    def set_auth_cookies(response: Response, token: str, csrf_token: str) -> None:
        secure = settings.app_env == "production"
        response.set_cookie(
            SESSION_COOKIE,
            token,
            max_age=settings.session_ttl_hours * 60 * 60,
            httponly=True,
            secure=secure,
            samesite="strict",
            path="/",
        )
        response.set_cookie(
            CSRF_COOKIE,
            csrf_token,
            max_age=settings.session_ttl_hours * 60 * 60,
            httponly=False,
            secure=secure,
            samesite="strict",
            path="/",
        )

    @app.get("/health")
    async def health():
        return {"estado": "ok"}

    @app.get("/auth/config")
    async def auth_config():
        return {"demo_login_enabled": settings.app_env in {"development", "test"}}

    @app.post("/auth/login")
    async def login(request: LoginRequest, response: Response):
        now = now_in_peru()
        with database.connect() as connection:
            connection.execute(
                "DELETE FROM sessions WHERE expires_at<=?", (now.isoformat(),)
            )
            user = connection.execute(
                "SELECT * FROM users WHERE lower(username)=lower(?) AND activo=1",
                (request.username.strip(),),
            ).fetchone()
        if user is None or not verify_password(
            request.password, user["salt"], user["password_hash"]
        ):
            raise HTTPException(status_code=401, detail="Usuario o contraseña incorrectos.")
        token = secrets.token_urlsafe(32)
        csrf_token = secrets.token_urlsafe(32)
        with database.connect() as connection:
            connection.execute(
                """
                INSERT INTO sessions(token_hash, user_id, creado_en, expires_at)
                VALUES (?, ?, ?, ?)
                """,
                (
                    hashlib.sha256(token.encode("utf-8")).hexdigest(),
                    user["user_id"],
                    now.isoformat(),
                    (now + timedelta(hours=settings.session_ttl_hours)).isoformat(),
                ),
            )
        set_auth_cookies(response, token, csrf_token)
        return {
            "actor_id": user["user_id"],
            "nombre": user["nombre"],
            "role": user["role"],
            "csrf_token": csrf_token,
        }

    @app.post("/auth/demo-login")
    async def demo_login(request: DemoLoginRequest, response: Response):
        actor = settings.tokens.get(request.token)
        if actor is None or actor[0] != request.role:
            raise HTTPException(status_code=401, detail="Token de demostración inválido.")
        csrf_token = secrets.token_urlsafe(32)
        set_auth_cookies(response, request.token, csrf_token)
        return {
            "actor_id": actor[1],
            "role": actor[0],
            "nombre": {
                "student": "Alumno / docente",
                "tutor": "Tutor de laboratorio",
                "intern": "Practicante",
            }[actor[0]],
            "csrf_token": csrf_token,
        }

    @app.get("/auth/session")
    async def get_session(request: Request):
        if not request.cookies.get(SESSION_COOKIE):
            return {"authenticated": False}
        csrf_token = request.cookies.get(CSRF_COOKIE)
        if not csrf_token:
            return {"authenticated": False}
        try:
            actor = await get_actor(request, None)
        except HTTPException as exc:
            if exc.status_code == 401:
                return {"authenticated": False}
            raise
        return {
            "authenticated": True,
            "actor_id": actor.actor_id,
            "role": actor.role,
            "nombre": actor.name
            or {
                "student": "Alumno / docente",
                "tutor": "Tutor de laboratorio",
                "intern": "Practicante",
            }[actor.role],
            "csrf_token": csrf_token,
        }

    @app.post("/auth/logout", status_code=204)
    async def logout(
        request: Request,
        response: Response,
        actor: Actor = Depends(get_actor),
        credentials=Depends(bearer),
    ):
        session_token = (
            credentials.credentials
            if credentials is not None
            else request.cookies.get(SESSION_COOKIE)
        )
        if session_token is not None:
            token_hash = hashlib.sha256(
                session_token.encode("utf-8")
            ).hexdigest()
            with database.connect() as connection:
                connection.execute(
                    "DELETE FROM sessions WHERE token_hash=?", (token_hash,)
                )
        response.delete_cookie(
            SESSION_COOKIE,
            path="/",
            secure=settings.app_env == "production",
            httponly=True,
            samesite="strict",
        )
        response.delete_cookie(
            CSRF_COOKIE,
            path="/",
            secure=settings.app_env == "production",
            httponly=False,
            samesite="strict",
        )

    @app.get("/users")
    async def list_users(actor: Actor = Depends(get_actor)):
        require_role(actor, "tutor")
        with database.connect() as connection:
            rows = connection.execute(
                """
                SELECT user_id AS id, username, nombre, role, activo, creado_en
                FROM users ORDER BY creado_en DESC
                """
            ).fetchall()
        return [dict(row) for row in rows]

    @app.post("/users", status_code=201)
    async def create_user(
        request: UserCreate,
        actor: Actor = Depends(get_actor),
    ):
        require_role(actor, "tutor")
        salt, password_hash = hash_password(request.password)
        prefix = {"student": "STU", "tutor": "TUT", "intern": "PRAC"}[
            request.role
        ]
        user_id = f"{prefix}-{uuid.uuid4().hex[:12].upper()}"
        try:
            with database.connect() as connection:
                connection.execute(
                    """
                    INSERT INTO users(
                        user_id, username, nombre, role, password_hash, salt, creado_en
                    ) VALUES (?, ?, ?, ?, ?, ?, ?)
                    """,
                    (
                        user_id,
                        request.username.strip(),
                        request.nombre.strip(),
                        request.role,
                        password_hash,
                        salt,
                        now_in_peru_iso(),
                    ),
                )
        except database.integrity_errors as exc:
            if database.is_username_conflict(exc):
                raise HTTPException(
                    status_code=409, detail="Ese nombre de usuario ya existe."
                ) from exc
            raise
        return {
            "id": user_id,
            "username": request.username.strip(),
            "nombre": request.nombre.strip(),
            "role": request.role,
        }

    @app.post("/users/{user_id}/reset-password", status_code=204)
    async def reset_user_password(
        user_id: str,
        request: PasswordReset,
        response: Response,
        actor: Actor = Depends(get_actor),
    ):
        require_role(actor, "tutor")
        salt, password_hash = hash_password(request.password)
        with database.connect() as connection:
            cursor = connection.execute(
                "UPDATE users SET password_hash=?, salt=? WHERE user_id=?",
                (password_hash, salt, user_id),
            )
            if cursor.rowcount == 0:
                raise HTTPException(status_code=404, detail="Usuario no encontrado.")
            connection.execute("DELETE FROM sessions WHERE user_id=?", (user_id,))
        if user_id == actor.actor_id:
            response.delete_cookie(
                SESSION_COOKIE,
                path="/",
                secure=settings.app_env == "production",
                httponly=True,
                samesite="strict",
            )
            response.delete_cookie(
                CSRF_COOKIE,
                path="/",
                secure=settings.app_env == "production",
                httponly=False,
                samesite="strict",
            )

    @app.patch("/users/{user_id}/status")
    async def update_user_status(
        user_id: str,
        request: UserStatusUpdate,
        actor: Actor = Depends(get_actor),
    ):
        require_role(actor, "tutor")
        if not request.activo and user_id == actor.actor_id:
            raise HTTPException(
                status_code=409, detail="No puedes desactivar tu propia cuenta."
            )
        with database.connect() as connection:
            database.begin_write(connection)
            user = connection.execute(
                "SELECT role, activo FROM users WHERE user_id=?", (user_id,)
            ).fetchone()
            if user is None:
                raise HTTPException(status_code=404, detail="Usuario no encontrado.")
            if (
                not request.activo
                and user["role"] == "intern"
                and user["activo"]
            ):
                active_tasks = connection.execute(
                    """
                    SELECT COUNT(*) AS count FROM tickets
                    WHERE asignado_a=? AND estado IN (?, ?)
                    """,
                    (
                        user_id,
                        "PENDIENTE_PRACTICANTE",
                        "EN_ATENCION",
                    ),
                ).fetchone()["count"]
                if active_tasks:
                    raise HTTPException(
                        status_code=409,
                        detail="El practicante tiene tareas activas; complétalas antes de desactivar la cuenta.",
                    )
            if (
                not request.activo
                and user["role"] == "tutor"
                and user["activo"]
            ):
                active_tutors = connection.execute(
                    "SELECT COUNT(*) AS count FROM users WHERE role='tutor' AND activo=1"
                ).fetchone()["count"]
                if active_tutors <= 1:
                    raise HTTPException(
                        status_code=409,
                        detail="Debe quedar al menos un tutor activo.",
                    )
            connection.execute(
                "UPDATE users SET activo=? WHERE user_id=?",
                (int(request.activo), user_id),
            )
            if not request.activo:
                connection.execute("DELETE FROM sessions WHERE user_id=?", (user_id,))
        return {"id": user_id, "activo": request.activo}

    @app.post("/tickets", response_model=TicketView, status_code=201)
    async def create_ticket(
        request: TicketCreate,
        actor: Actor = Depends(get_actor),
    ):
        require_role(actor, "student")
        if request.solicitante_id != actor.actor_id:
            raise HTTPException(
                status_code=403,
                detail="El ticket debe pertenecer al usuario autenticado.",
            )
        return await orchestrator.create_ticket(request)

    @app.get("/tickets/mine", response_model=list[TicketView])
    async def my_tickets(actor: Actor = Depends(get_actor)):
        require_role(actor, "student")
        return orchestrator.student_tickets(actor.actor_id)

    @app.get("/tickets/{ticket_id}", response_model=TicketView)
    async def get_ticket(ticket_id: str, actor: Actor = Depends(get_actor)):
        ticket = _get_ticket(orchestrator, ticket_id)
        if actor.role == "student" and ticket["solicitante_id"] != actor.actor_id:
            raise HTTPException(status_code=403, detail="No puedes ver este ticket.")
        if actor.role == "intern" and ticket["asignado_a"] != actor.actor_id:
            raise HTTPException(status_code=403, detail="No tienes esta tarea asignada.")
        if actor.role not in {"student", "tutor", "intern"}:
            raise HTTPException(status_code=403, detail="No tienes permiso para esta operación.")
        return ticket

    @app.get("/tickets/{ticket_id}/events", response_model=list[EventView])
    async def get_events(ticket_id: str, actor: Actor = Depends(get_actor)):
        ticket = _get_ticket(orchestrator, ticket_id)
        if actor.role == "student" and ticket["solicitante_id"] != actor.actor_id:
            raise HTTPException(status_code=403, detail="No puedes ver este ticket.")
        if actor.role == "intern" and ticket["asignado_a"] != actor.actor_id:
            raise HTTPException(status_code=403, detail="No tienes esta tarea asignada.")
        if actor.role not in {"student", "tutor", "intern"}:
            raise HTTPException(status_code=403, detail="No tienes permiso para esta operación.")
        return orchestrator.events(ticket_id)

    @app.post("/tickets/{ticket_id}/feedback", response_model=TicketView)
    async def ticket_feedback(
        ticket_id: str,
        feedback: ResolutionFeedback,
        actor: Actor = Depends(get_actor),
    ):
        require_role(actor, "student")
        try:
            return orchestrator.submit_student_feedback(
                ticket_id, actor.actor_id, feedback.solucionado
            )
        except KeyError:
            raise HTTPException(status_code=404, detail="Ticket no encontrado.")
        except PermissionError as exc:
            raise HTTPException(status_code=403, detail=str(exc))
        except ValueError as exc:
            raise HTTPException(status_code=409, detail=str(exc))

    @app.post("/tickets/{ticket_id}/tutor-decision", response_model=TicketView)
    async def tutor_decision(
        ticket_id: str,
        decision: TutorDecision,
        actor: Actor = Depends(get_actor),
    ):
        require_role(actor, "tutor")
        try:
            return orchestrator.tutor_decision(
                ticket_id,
                actor.actor_id,
                decision.aprobar_visita,
                decision.practicante_id,
                decision.prioridad,
                decision.comentario,
                {
                    actor_id
                    for role, actor_id in settings.tokens.values()
                    if role == "intern"
                },
            )
        except KeyError:
            raise HTTPException(status_code=404, detail="Ticket no encontrado.")
        except ValueError as exc:
            raise HTTPException(status_code=409, detail=str(exc))

    @app.post(
        "/tickets/{ticket_id}/tutor-resolve-escalation",
        response_model=TicketView,
    )
    async def resolve_escalated_ticket(
        ticket_id: str,
        resolution: TutorEscalationResolution,
        actor: Actor = Depends(get_actor),
    ):
        require_role(actor, "tutor")
        try:
            return orchestrator.resolve_intern_escalation(
                ticket_id, actor.actor_id, resolution.nota
            )
        except KeyError:
            raise HTTPException(status_code=404, detail="Ticket no encontrado.")
        except ValueError as exc:
            raise HTTPException(status_code=409, detail=str(exc))

    @app.get("/intern/tasks", response_model=list[TicketView])
    async def intern_tasks(actor: Actor = Depends(get_actor)):
        require_role(actor, "intern")
        return orchestrator.intern_tasks(actor.actor_id)

    @app.get(
        "/intern/tasks/resolved",
        response_model=list[InternResolvedTaskView],
    )
    async def intern_resolved_tasks(actor: Actor = Depends(get_actor)):
        require_role(actor, "intern")
        return orchestrator.intern_resolved_tasks(actor.actor_id)

    @app.post("/intern/tasks/{ticket_id}/start", response_model=TicketView)
    async def start_task(ticket_id: str, actor: Actor = Depends(get_actor)):
        require_role(actor, "intern")
        try:
            return orchestrator.start_intern_task(ticket_id, actor.actor_id)
        except KeyError:
            raise HTTPException(status_code=404, detail="Ticket no encontrado.")
        except (ValueError, PermissionError) as exc:
            raise HTTPException(status_code=409, detail=str(exc))

    @app.post("/intern/tasks/{ticket_id}/complete", response_model=TicketView)
    async def complete_task(
        ticket_id: str,
        update: InternUpdate,
        actor: Actor = Depends(get_actor),
    ):
        require_role(actor, "intern")
        try:
            return orchestrator.update_intern_task(
                ticket_id, actor.actor_id, update.nota, update.escalar
            )
        except KeyError:
            raise HTTPException(status_code=404, detail="Ticket no encontrado.")
        except (ValueError, PermissionError) as exc:
            raise HTTPException(status_code=409, detail=str(exc))

    @app.get("/tutors/pending", response_model=list[TutorReviewView])
    async def pending_tickets(actor: Actor = Depends(get_actor)):
        require_role(actor, "tutor")
        database = orchestrator.database
        with database.connect() as connection:
            rows = connection.execute(
                "SELECT ticket_id FROM tickets WHERE estado=? ORDER BY creado_en",
                ("PENDIENTE_APROBACION_TUTOR",),
            ).fetchall()
        return [
            {
                **orchestrator.get_ticket(row["ticket_id"]),
                "analisis": orchestrator.get_analysis(row["ticket_id"]),
                "nota_escalamiento": orchestrator.intern_escalation_note(
                    row["ticket_id"]
                ),
            }
            for row in rows
        ]

    @app.get("/interns")
    async def list_interns(actor: Actor = Depends(get_actor)):
        require_role(actor, "tutor")
        with database.connect() as connection:
            rows = connection.execute(
                """
                SELECT user_id AS id, nombre
                FROM users WHERE role='intern' AND activo=1
                ORDER BY lower(nombre)
                """
            ).fetchall()
        return [dict(row) for row in rows]

    @app.get("/notifications")
    async def list_notifications(
        actor: Actor = Depends(get_actor),
        limit: int = Query(default=30, ge=1, le=100),
    ):
        with database.connect() as connection:
            unread_count = connection.execute(
                """
                SELECT COUNT(*) AS count FROM notifications
                WHERE user_id=? AND leido_en IS NULL
                """,
                (actor.actor_id,),
            ).fetchone()["count"]
            rows = connection.execute(
                """
                SELECT notification_id AS id, ticket_id, title, message, creado_en, leido_en
                FROM notifications WHERE user_id=?
                ORDER BY notification_id DESC LIMIT ?
                """,
                (actor.actor_id, limit),
            ).fetchall()
        return {"unread_count": unread_count, "items": [dict(row) for row in rows]}

    @app.post("/notifications/{notification_id}/read", status_code=204)
    async def mark_notification_read(
        notification_id: int,
        actor: Actor = Depends(get_actor),
    ):
        with database.connect() as connection:
            cursor = connection.execute(
                """
                UPDATE notifications SET leido_en=?
                WHERE notification_id=? AND user_id=? AND leido_en IS NULL
                """,
                (
                    now_in_peru_iso(),
                    notification_id,
                    actor.actor_id,
                ),
            )
            if cursor.rowcount == 0:
                exists = connection.execute(
                    "SELECT 1 FROM notifications WHERE notification_id=? AND user_id=?",
                    (notification_id, actor.actor_id),
                ).fetchone()
                if exists is None:
                    raise HTTPException(
                        status_code=404, detail="Notificación no encontrada."
                    )

    @app.get("/reports/tickets.csv")
    async def ticket_report(
        actor: Actor = Depends(get_actor),
        desde: date | None = None,
        hasta: date | None = None,
        estado: str | None = None,
        origen: str | None = None,
        modalidad: str | None = None,
    ):
        require_role(actor, "tutor")
        if desde and hasta and desde > hasta:
            raise HTTPException(
                status_code=422, detail="'desde' no puede ser posterior a 'hasta'."
            )
        valid_statuses = {
            "INVESTIGANDO",
            "PENDIENTE_APROBACION_TUTOR",
            "PENDIENTE_PRACTICANTE",
            "EN_ATENCION",
            "ESPERANDO_USUARIO",
            "RESUELTO",
            "ESCALADO",
        }
        if estado is not None and estado not in valid_statuses:
            raise HTTPException(status_code=422, detail="Estado de ticket no válido.")
        if origen is not None and origen not in {"local", "internet"}:
            raise HTTPException(status_code=422, detail="Origen de solución no válido.")
        if modalidad is not None and modalidad not in {"remoto", "practicante"}:
            raise HTTPException(status_code=422, detail="Modalidad de resolución no válida.")
        conditions = []
        parameters: list[str] = []
        if desde:
            conditions.append("t.creado_en>=?")
            start = datetime.combine(desde, time.min, PERU_TIMEZONE)
            parameters.append(start.isoformat())
        if hasta:
            conditions.append("t.creado_en<?")
            end = datetime.combine(
                hasta + timedelta(days=1), time.min, PERU_TIMEZONE
            )
            parameters.append(end.isoformat())
        if estado:
            conditions.append("t.estado=?")
            parameters.append(estado)
        query = """
            SELECT t.ticket_id, t.creado_en, t.actualizado_en, t.estado,
                t.prioridad, t.categoria, t.solicitante_id,
                COALESCE(requester.nombre, t.solicitante_id) AS solicitante_nombre,
                t.asignado_a,
                assigned.nombre AS asignado_nombre, t.asunto, t.descripcion,
                t.respuesta, t.documentacion_json, t.propuesta_json,
                resolution.tipo AS tipo_resolucion,
                resolution.creado_en AS fecha_resolucion,
                resolution.detalle_json AS detalle_resolucion_json
            FROM tickets AS t
            LEFT JOIN users AS requester ON requester.user_id=t.solicitante_id
            LEFT JOIN users AS assigned ON assigned.user_id=t.asignado_a
            LEFT JOIN ticket_events AS resolution
                ON resolution.event_id=(
                    SELECT MAX(candidate.event_id)
                    FROM ticket_events AS candidate
                    WHERE candidate.ticket_id=t.ticket_id
                        AND candidate.tipo IN (
                            'SOLUCION_CONFIRMADA', 'TAREA_COMPLETADA',
                            'TUTOR_RESOLVIO_ESCALAMIENTO'
                        )
                )
        """
        if conditions:
            query += " WHERE " + " AND ".join(conditions)
        query += " ORDER BY t.creado_en DESC"
        with database.connect() as connection:
            rows = connection.execute(query, parameters).fetchall()
        output = io.StringIO(newline="")
        writer = csv.writer(output)
        writer.writerow(
            [
                "ticket_id",
                "creado_en",
                "fecha_resolucion",
                "estado",
                "prioridad",
                "categoria",
                "docente_nombre",
                "solicitante_id",
                "practicante_nombre",
                "asignado_a",
                "asunto",
                "descripcion",
                "origen_ayuda",
                "modalidad_resolucion",
                "fuentes_consultadas",
                "pasos_remotos",
                "detalle_resolucion",
                "respuesta",
            ]
        )
        for row in rows:
            documentation = (
                database.decode(row["documentacion_json"])
                if row["documentacion_json"]
                else {}
            )
            proposal = (
                json.loads(row["propuesta_json"]) if row["propuesta_json"] else {}
            )
            local_articles = documentation.get("articulos", [])
            web_sources = proposal.get("fuentes_web", [])
            has_local_source = bool(local_articles)
            has_web_source = bool(web_sources)
            if has_local_source and has_web_source:
                source_label = "Base local e internet"
            elif has_local_source:
                source_label = "Base local"
            elif has_web_source:
                source_label = "Internet"
            else:
                source_label = "Sin fuente registrada"

            if row["tipo_resolucion"] == "SOLUCION_CONFIRMADA":
                resolution_mode = "Remoto con instrucciones"
            elif row["tipo_resolucion"] == "TAREA_COMPLETADA":
                resolution_mode = "Atención por practicante"
            elif row["tipo_resolucion"] == "TUTOR_RESOLVIO_ESCALAMIENTO":
                resolution_mode = "Cierre por tutor tras escalamiento"
            else:
                resolution_mode = "Sin resolución registrada"
            if origen == "local" and not has_local_source:
                continue
            if origen == "internet" and not has_web_source:
                continue
            if modalidad == "remoto" and resolution_mode != "Remoto con instrucciones":
                continue
            if modalidad == "practicante" and resolution_mode != "Atención por practicante":
                continue

            resolution_details = (
                database.decode(row["detalle_resolucion_json"])
                if row["detalle_resolucion_json"]
                else {}
            )
            resolution_note = resolution_details.get("nota") or row["respuesta"]
            article_titles = [
                article.get("titulo") or article.get("id", "")
                for article in local_articles
            ]
            source_titles = article_titles + [
                f"{source.get('title', '')} ({source.get('url', '')})"
                for source in web_sources
            ]
            values = [
                row["ticket_id"],
                row["creado_en"],
                row["fecha_resolucion"]
                or (row["actualizado_en"] if row["estado"] == "RESUELTO" else ""),
                row["estado"],
                row["prioridad"],
                row["categoria"],
                row["solicitante_nombre"],
                row["solicitante_id"],
                row["asignado_nombre"],
                row["asignado_a"],
                row["asunto"],
                row["descripcion"],
                source_label,
                resolution_mode,
                "; ".join(source_titles),
                "; ".join(proposal.get("pasos_remotos", [])),
                resolution_note,
                row["respuesta"],
            ]
            writer.writerow([_safe_csv_value(value) for value in values])
        return Response(
            content="\ufeff" + output.getvalue(),
            media_type="text/csv; charset=utf-8",
            headers={"Content-Disposition": 'attachment; filename="tickets.csv"'},
        )

    frontend_build = ROOT_DIR / "frontend" / "dist"
    if frontend_build.is_dir():
        app.mount(
            "/",
            StaticFiles(directory=frontend_build, html=True),
            name="ui",
        )
    return app


def _get_ticket(orchestrator: TicketOrchestrator, ticket_id: str) -> dict:
    try:
        return orchestrator.get_ticket(ticket_id)
    except KeyError:
        raise HTTPException(status_code=404, detail="Ticket no encontrado.")


def _safe_csv_value(value: object) -> str:
    text = "" if value is None else str(value)
    if text.lstrip().startswith(("=", "+", "-", "@", "\t", "\r")):
        return "'" + text
    return text


def _ensure_bootstrap_tutor(database: Database, settings: Settings) -> None:
    if settings.app_env != "production":
        return
    with database.connect() as connection:
        database.begin_write(connection)
        active_tutor = connection.execute(
            "SELECT 1 FROM users WHERE role='tutor' AND activo=1 LIMIT 1"
        ).fetchone()
        if active_tutor is not None:
            return
        if not settings.initial_tutor_username or not settings.initial_tutor_password:
            raise RuntimeError(
                "Producción requiere un tutor activo o INITIAL_TUTOR_USERNAME y "
                "INITIAL_TUTOR_PASSWORD para crear la primera cuenta."
            )
        try:
            initial_tutor = UserCreate(
                username=settings.initial_tutor_username,
                nombre=settings.initial_tutor_name,
                role="tutor",
                password=settings.initial_tutor_password,
            )
        except ValidationError as exc:
            raise RuntimeError(
                "Las credenciales iniciales del tutor no son válidas."
            ) from exc
        salt, password_hash = hash_password(initial_tutor.password)
        try:
            connection.execute(
                """
                INSERT INTO users(
                    user_id, username, nombre, role, password_hash, salt, creado_en
                ) VALUES (?, ?, ?, 'tutor', ?, ?, ?)
                """,
                (
                    f"TUT-{uuid.uuid4().hex[:12].upper()}",
                    initial_tutor.username,
                    initial_tutor.nombre,
                    password_hash,
                    salt,
                    now_in_peru_iso(),
                ),
            )
        except database.integrity_errors as exc:
            raise RuntimeError(
                "No se pudo crear el tutor inicial; verifica que el usuario no exista."
            ) from exc


app = create_app()
