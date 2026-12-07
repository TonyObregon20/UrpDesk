import asyncio
import json
import uuid
from time import perf_counter
from typing import Any

from backend.app.agents import AgentError, CoordinatorAgent
from backend.app.database import Database
from backend.app.policy import (
    determine_priority,
    requires_physical_inspection,
    requires_sensitive_review,
)
from backend.app.schemas import (
    AgentInvestigationResult,
    AgentStageEvent,
    Priority,
    KnowledgeResult,
    DiagnosticsResult,
    ResolutionProposal,
    TicketCreate,
    TicketStatus,
)
from backend.app.time_utils import now_in_peru_iso


class TicketOrchestrator:
    def __init__(
        self,
        database: Database,
        coordinator: CoordinatorAgent,
        investigation_timeout_seconds: int = 60,
    ):
        if not 1 <= investigation_timeout_seconds <= 300:
            raise ValueError(
                "investigation_timeout_seconds debe estar entre 1 y 300."
            )
        self.database = database
        self.coordinator = coordinator
        self.investigation_timeout_seconds = investigation_timeout_seconds

    @staticmethod
    def now() -> str:
        return now_in_peru_iso()

    def _event(
        self, connection, ticket_id: str, kind: str, actor: str, detail: dict
    ) -> None:
        connection.execute(
            """
            INSERT INTO ticket_events(ticket_id, creado_en, tipo, actor_id, detalle_json)
            VALUES (?, ?, ?, ?, ?)
            """,
            (ticket_id, self.now(), kind, actor, self.database.encode(detail)),
        )

    def _notify(
        self,
        connection,
        user_id: str,
        ticket_id: str,
        title: str,
        message: str,
    ) -> None:
        user = connection.execute(
            "SELECT 1 FROM users WHERE user_id=? AND activo=1", (user_id,)
        ).fetchone()
        if user is not None:
            connection.execute(
                """
                INSERT INTO notifications(user_id, ticket_id, title, message, creado_en)
                VALUES (?, ?, ?, ?, ?)
                """,
                (user_id, ticket_id, title, message, self.now()),
            )

    def _notify_student(
        self, connection, ticket_id: str, title: str, message: str
    ) -> None:
        ticket = connection.execute(
            "SELECT solicitante_id FROM tickets WHERE ticket_id=?", (ticket_id,)
        ).fetchone()
        if ticket is not None:
            self._notify(connection, ticket["solicitante_id"], ticket_id, title, message)

    def _notify_tutors(
        self, connection, ticket_id: str, title: str, message: str
    ) -> None:
        tutors = connection.execute(
            "SELECT user_id FROM users WHERE role='tutor' AND activo=1"
        ).fetchall()
        for tutor in tutors:
            self._notify(connection, tutor["user_id"], ticket_id, title, message)

    async def create_ticket(self, request: TicketCreate) -> dict:
        ticket_id = f"TCK-{uuid.uuid4().hex[:12].upper()}"
        trace_id = f"TR-{uuid.uuid4().hex[:12].upper()}"
        now = self.now()
        with self.database.connect() as connection:
            connection.execute(
                """
                INSERT INTO tickets(
                    ticket_id, trace_id, solicitante_id, ubicacion_json, asunto,
                    descripcion, estado, creado_en, actualizado_en
                ) VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?)
                """,
                (
                    ticket_id,
                    trace_id,
                    request.solicitante_id,
                    self.database.encode(request.ubicacion.model_dump()),
                    request.asunto,
                    request.descripcion,
                    TicketStatus.INVESTIGANDO.value,
                    now,
                    now,
                ),
            )
            self._event(
                connection,
                ticket_id,
                "TICKET_RECIBIDO",
                request.solicitante_id,
                {"trace_id": trace_id},
            )

        stage_events: list[AgentStageEvent] = []
        investigation_started = perf_counter()
        try:
            async with asyncio.timeout(self.investigation_timeout_seconds):
                results: AgentInvestigationResult = await self.coordinator.investigate(
                    request,
                    trace_id=trace_id,
                    stage_events=stage_events,
                )
        except (AgentError, TimeoutError) as exc:
            timeout_unit = (
                "segundo"
                if self.investigation_timeout_seconds == 1
                else "segundos"
            )
            error_message = (
                f"La investigación superó el límite de "
                f"{self.investigation_timeout_seconds} {timeout_unit}."
                if isinstance(exc, TimeoutError)
                else str(exc)
            )
            with self.database.connect() as connection:
                connection.execute(
                    """
                    UPDATE tickets SET estado=?, motivo_revision=?, respuesta=?,
                        error_procesamiento=?, actualizado_en=? WHERE ticket_id=?
                    """,
                    (
                        TicketStatus.PENDIENTE_APROBACION_TUTOR.value,
                        "La investigación automática falló y requiere revisión manual.",
                        "No pudimos analizar automáticamente el ticket. "
                        "Fue enviado al tutor para revisión.",
                        error_message,
                        self.now(),
                        ticket_id,
                    ),
                )
                for stage_event in stage_events:
                    self._event(
                        connection,
                        ticket_id,
                        "ETAPA_AGENTE",
                        stage_event.agente,
                        stage_event.model_dump(),
                    )
                self._event(
                    connection,
                    ticket_id,
                    "FALLO_DE_AGENTE",
                    "system",
                    {
                        "trace_id": trace_id,
                        "error": error_message,
                        "tipo_error": type(exc).__name__,
                        "duracion_investigacion_ms": max(
                            0,
                            round((perf_counter() - investigation_started) * 1000),
                        ),
                        "accion": "escalado_a_soporte",
                    },
                )
                self._notify_student(
                    connection,
                    ticket_id,
                    "Ticket enviado al tutor",
                    "La investigación automática falló y el caso requiere revisión manual.",
                )
                self._notify_tutors(
                    connection,
                    ticket_id,
                    "Ticket requiere revisión",
                    f"El ticket {ticket_id} requiere revisión porque falló la investigación automática.",
                )
            return self.get_ticket(ticket_id)

        classification = results.classification
        documentation: KnowledgeResult = results.documentation
        diagnostics: DiagnosticsResult = results.diagnostics
        proposal: ResolutionProposal = results.proposal
        priority, priority_reason = determine_priority(classification)
        physical_rule_applies = requires_physical_inspection(request.descripcion)
        sensitive_rule_applies = requires_sensitive_review(request.descripcion)
        no_remote_steps = not proposal.pasos_remotos
        requires_onsite = physical_rule_applies or (
            proposal.requiere_atencion_presencial and no_remote_steps
        )
        missing_web_sources = (
            not documentation.articulos and not proposal.fuentes_web
        )
        requires_human = (
            requires_onsite
            or proposal.accion_sensible
            or sensitive_rule_applies
            or missing_web_sources
            or no_remote_steps
        )
        review_reasons = []
        if requires_onsite:
            review_reasons.append(
                proposal.motivo_presencial
                or "La descripción indica una posible falla física."
            )
        if proposal.accion_sensible or sensitive_rule_applies:
            review_reasons.append(
                "La solicitud puede implicar una operación sensible."
            )
        if missing_web_sources:
            review_reasons.append(
                "No se encontró una fuente web verificable para la orientación remota."
            )
        if no_remote_steps:
            review_reasons.append(
                "La IA no propuso pasos remotos para que el solicitante los pruebe."
            )
        review_reason = "; ".join(review_reasons) or None
        status = (
            TicketStatus.PENDIENTE_APROBACION_TUTOR
            if requires_human
            else TicketStatus.ESPERANDO_USUARIO
        )
        response = proposal.respuesta_usuario
        if requires_human:
            if missing_web_sources and not requires_onsite and not (
                proposal.accion_sensible or sensitive_rule_applies
            ):
                response = (
                    "No se encontró una fuente web verificable para una "
                    "orientación remota. El tutor revisará tu ticket."
                )
            elif no_remote_steps and not requires_onsite and not (
                proposal.accion_sensible or sensitive_rule_applies
            ):
                response = (
                    "No se encontraron pasos remotos seguros para probar. "
                    "El tutor revisará tu ticket."
                )
            else:
                onsite_message = (
                    "La descripción requiere inspección física del equipo. "
                    if physical_rule_applies and not proposal.requiere_atencion_presencial
                    else ""
                )
                response = (
                    "Tu ticket requiere revisión del tutor antes de programar una "
                    "atención presencial o acción sensible. "
                    + onsite_message
                    + proposal.respuesta_usuario
                )
        now = self.now()
        with self.database.connect() as connection:
            connection.execute(
                """
                UPDATE tickets SET categoria=?, prioridad=?, motivo_prioridad=?,
                    motivo_revision=?, estado=?, requiere_atencion_presencial=?, respuesta=?,
                    clasificacion_json=?, documentacion_json=?, diagnostico_json=?,
                    propuesta_json=?, actualizado_en=? WHERE ticket_id=?
                """,
                (
                    classification.categoria,
                    priority.value,
                    priority_reason,
                    review_reason,
                    status.value,
                    int(requires_onsite),
                    response,
                    classification.model_dump_json(),
                    self.database.encode(documentation.model_dump()),
                    self.database.encode(diagnostics.model_dump()),
                    proposal.model_dump_json(),
                    now,
                    ticket_id,
                ),
            )
            for stage_event in stage_events:
                self._event(
                    connection,
                    ticket_id,
                    "ETAPA_AGENTE",
                    stage_event.agente,
                    stage_event.model_dump(),
                )
            self._event(
                connection,
                ticket_id,
                "INVESTIGACION_COMPLETADA",
                "coordinator",
                {
                    "trace_id": trace_id,
                    "duracion_investigacion_ms": max(
                        0,
                        round((perf_counter() - investigation_started) * 1000),
                    ),
                    "prioridad_sugerida_por_ia": classification.prioridad_sugerida.value,
                    "prioridad_aplicada": priority.value,
                    "motivo_prioridad": priority_reason,
                    "requiere_atencion_presencial": requires_onsite,
                    "requiere_revision_humana": requires_human,
                    "motivo_revision": review_reason,
                    "regla_inspeccion_fisica_aplicada": physical_rule_applies,
                    "regla_revision_sensible_aplicada": sensitive_rule_applies,
                },
            )
            self._notify_student(
                connection,
                ticket_id,
                "Ticket actualizado",
                f"El ticket {ticket_id} está {status.value.replace('_', ' ').lower()}.",
            )
            if requires_human:
                self._notify_tutors(
                    connection,
                    ticket_id,
                    "Ticket pendiente de revisión",
                    f"El ticket {ticket_id} requiere revisión del tutor.",
                )
        return self.get_ticket(ticket_id)

    def get_ticket(self, ticket_id: str) -> dict:
        with self.database.connect() as connection:
            row = connection.execute(
                "SELECT * FROM tickets WHERE ticket_id=?", (ticket_id,)
            ).fetchone()
        if row is None:
            raise KeyError(ticket_id)
        return self._public_ticket(dict(row))

    def student_tickets(self, student_id: str) -> list[dict]:
        with self.database.connect() as connection:
            rows = connection.execute(
                """
                SELECT * FROM tickets WHERE solicitante_id=?
                ORDER BY creado_en DESC
                """,
                (student_id,),
            ).fetchall()
        return [self._public_ticket(dict(row)) for row in rows]

    def _public_ticket(self, row: dict) -> dict:
        proposal = json.loads(row["propuesta_json"]) if row["propuesta_json"] else None
        documentation = (
            self.database.decode(row["documentacion_json"])
            if row["documentacion_json"]
            else {}
        )
        requester_name = row.get("solicitante_nombre")
        if requester_name is None:
            with self.database.connect() as connection:
                requester = connection.execute(
                    "SELECT nombre FROM users WHERE user_id=?",
                    (row["solicitante_id"],),
                ).fetchone()
            requester_name = (
                requester["nombre"] if requester else row["solicitante_id"]
            )
        return {
            "ticket_id": row["ticket_id"],
            "trace_id": row["trace_id"],
            "solicitante_id": row["solicitante_id"],
            "solicitante_nombre": requester_name,
            "ubicacion": self.database.decode(row["ubicacion_json"]),
            "asunto": row["asunto"],
            "descripcion": row["descripcion"],
            "categoria": row["categoria"],
            "prioridad": row["prioridad"],
            "motivo_prioridad": row["motivo_prioridad"],
            "motivo_revision": row["motivo_revision"],
            "estado": row["estado"],
            "requiere_atencion_presencial": (
                None
                if row["requiere_atencion_presencial"] is None
                else bool(row["requiere_atencion_presencial"])
            ),
            "respuesta": row["respuesta"],
            "orientacion_sugerida": (
                proposal["respuesta_usuario"] if proposal else None
            ),
            "pasos_sugeridos": proposal["pasos_remotos"] if proposal else [],
            "fuentes_locales": documentation.get("articulos", []),
            "fuentes_web": proposal.get("fuentes_web", []) if proposal else [],
            "search_entry_point": (
                proposal.get("search_entry_point") if proposal else None
            ),
            "error_procesamiento": row["error_procesamiento"],
            "creado_en": row["creado_en"],
            "asignado_a": row["asignado_a"],
        }

    def events(self, ticket_id: str) -> list[dict]:
        self.get_ticket(ticket_id)
        with self.database.connect() as connection:
            rows = connection.execute(
                """
                SELECT creado_en, tipo, actor_id, detalle_json
                FROM ticket_events WHERE ticket_id=? ORDER BY event_id
                """,
                (ticket_id,),
            ).fetchall()
        return [
            {
                "creado_en": row["creado_en"],
                "tipo": row["tipo"],
                "actor_id": row["actor_id"],
                "detalle": self.database.decode(row["detalle_json"]),
            }
            for row in rows
        ]

    def get_analysis(self, ticket_id: str) -> dict:
        with self.database.connect() as connection:
            row = connection.execute(
                """
                SELECT clasificacion_json, documentacion_json, diagnostico_json,
                    propuesta_json
                FROM tickets WHERE ticket_id=?
                """,
                (ticket_id,),
            ).fetchone()
        if row is None:
            raise KeyError(ticket_id)
        return {
            "clasificacion_ia": (
                json.loads(row["clasificacion_json"])
                if row["clasificacion_json"]
                else None
            ),
            "documentacion": (
                self.database.decode(row["documentacion_json"])
                if row["documentacion_json"]
                else None
            ),
            "diagnostico": (
                self.database.decode(row["diagnostico_json"])
                if row["diagnostico_json"]
                else None
            ),
            "propuesta_resolutor": (
                json.loads(row["propuesta_json"]) if row["propuesta_json"] else None
            ),
        }

    def submit_student_feedback(
        self, ticket_id: str, student_id: str, solved: bool
    ) -> dict:
        ticket = self.get_ticket(ticket_id)
        if ticket["solicitante_id"] != student_id:
            raise PermissionError("No puedes actualizar este ticket.")
        if ticket["estado"] != TicketStatus.ESPERANDO_USUARIO.value:
            raise ValueError("El ticket no está esperando una respuesta del usuario.")

        if solved:
            state = TicketStatus.RESUELTO
            response = "El solicitante confirmó que los pasos remotos resolvieron el problema."
            review_reason = None
        else:
            state = TicketStatus.PENDIENTE_APROBACION_TUTOR
            response = (
                "Los pasos remotos no resolvieron el problema. "
                "El caso quedó pendiente de revisión del tutor."
            )
            review_reason = (
                "El solicitante probó los pasos remotos y el problema continúa."
            )

        with self.database.connect() as connection:
            connection.execute(
                """
                UPDATE tickets SET estado=?, requiere_atencion_presencial=?,
                    motivo_revision=?, respuesta=?, actualizado_en=?
                WHERE ticket_id=?
                """,
                (
                    state.value,
                    0 if solved else 1,
                    review_reason,
                    response,
                    self.now(),
                    ticket_id,
                ),
            )
            self._event(
                connection,
                ticket_id,
                "SOLUCION_CONFIRMADA" if solved else "ESCALADO_POR_USUARIO",
                student_id,
                {"solucionado": solved},
            )
            self._notify_student(
                connection,
                ticket_id,
                "Ticket resuelto" if solved else "Ticket enviado al tutor",
                response,
            )
            if not solved:
                self._notify_tutors(
                    connection,
                    ticket_id,
                    "Ticket requiere revisión",
                    f"El solicitante indica que el ticket {ticket_id} sigue sin resolverse.",
                )
        return self.get_ticket(ticket_id)

    def tutor_decision(
        self,
        ticket_id: str,
        tutor_id: str,
        approve: bool,
        intern_id: str | None,
        priority: Priority | None,
        comment: str | None,
        legacy_intern_ids: set[str] | None = None,
    ) -> dict:
        ticket = self.get_ticket(ticket_id)
        if ticket["estado"] != TicketStatus.PENDIENTE_APROBACION_TUTOR.value:
            raise ValueError("El ticket no está pendiente de aprobación del tutor.")
        if self.intern_escalation_note(ticket_id) is not None:
            raise ValueError(
                "El practicante escaló este ticket; el tutor debe resolverlo "
                "sin reasignarlo."
            )
        if approve:
            with self.database.connect() as connection:
                intern = connection.execute(
                    "SELECT 1 FROM users WHERE user_id=? AND role='intern' AND activo=1",
                    (intern_id,),
                ).fetchone()
            if intern is None and intern_id not in (legacy_intern_ids or set()):
                raise ValueError("Selecciona un practicante válido.")
        if not approve and intern_id is not None:
            raise ValueError("No se debe asignar practicante si se rechaza la visita.")
        state = (
            TicketStatus.PENDIENTE_PRACTICANTE
            if approve
            else TicketStatus.ESCALADO
        )
        response = (
            f"El tutor aprobó la visita y asignó la tarea a {intern_id}."
            if approve
            else "El tutor rechazó la visita y derivó el caso a soporte manual."
        )
        with self.database.connect() as connection:
            connection.execute(
                """
                UPDATE tickets SET estado=?, asignado_a=?,
                    prioridad=COALESCE(?, prioridad), respuesta=?, actualizado_en=?
                WHERE ticket_id=?
                """,
                (
                    state.value,
                    intern_id if approve else None,
                    priority.value if priority else None,
                    response,
                    self.now(),
                    ticket_id,
                ),
            )
            self._event(
                connection,
                ticket_id,
                "VISITA_APROBADA" if approve else "VISITA_RECHAZADA",
                tutor_id,
                {
                    "practicante_id": intern_id,
                    "prioridad": priority.value if priority else ticket["prioridad"],
                    "comentario": comment,
                },
            )
            self._notify_student(
                connection,
                ticket_id,
                "Decisión del tutor",
                response,
            )
            if approve and intern_id is not None:
                self._notify(
                    connection,
                    intern_id,
                    ticket_id,
                    "Nueva tarea asignada",
                    f"El tutor te asignó el ticket {ticket_id}.",
                )
        return self.get_ticket(ticket_id)

    def intern_escalation_note(self, ticket_id: str) -> str | None:
        ticket = self.get_ticket(ticket_id)
        if ticket["estado"] != TicketStatus.PENDIENTE_APROBACION_TUTOR.value:
            return None
        with self.database.connect() as connection:
            row = connection.execute(
                """
                SELECT tipo, detalle_json FROM ticket_events
                WHERE ticket_id=? ORDER BY event_id DESC LIMIT 1
                """,
                (ticket_id,),
            ).fetchone()
        if row is None or row["tipo"] != "TAREA_ESCALADA":
            return None
        detail = self.database.decode(row["detalle_json"])
        return detail.get("nota")

    def resolve_intern_escalation(
        self, ticket_id: str, tutor_id: str, note: str
    ) -> dict:
        ticket = self.get_ticket(ticket_id)
        if ticket["estado"] != TicketStatus.PENDIENTE_APROBACION_TUTOR.value:
            raise ValueError("El ticket no está pendiente de revisión del tutor.")
        intern_note = self.intern_escalation_note(ticket_id)
        if intern_note is None:
            raise ValueError("El ticket no fue escalado por un practicante.")
        response = "El tutor revisó el caso escalado y cerró el ticket como resuelto."
        with self.database.connect() as connection:
            connection.execute(
                """
                UPDATE tickets SET estado=?, motivo_revision=NULL,
                    requiere_atencion_presencial=0, respuesta=?, actualizado_en=?
                WHERE ticket_id=?
                """,
                (TicketStatus.RESUELTO.value, response, self.now(), ticket_id),
            )
            self._event(
                connection,
                ticket_id,
                "TUTOR_RESOLVIO_ESCALAMIENTO",
                tutor_id,
                {"nota": note, "nota_practicante": intern_note},
            )
            self._notify_student(
                connection, ticket_id, "Ticket resuelto", response
            )
        return self.get_ticket(ticket_id)

    def intern_tasks(self, intern_id: str) -> list[dict]:
        with self.database.connect() as connection:
            rows = connection.execute(
                """
                SELECT * FROM tickets WHERE asignado_a=?
                    AND estado IN (?, ?) ORDER BY creado_en
                """,
                (
                    intern_id,
                    TicketStatus.PENDIENTE_PRACTICANTE.value,
                    TicketStatus.EN_ATENCION.value,
                ),
            ).fetchall()
        return [self._public_ticket(dict(row)) for row in rows]

    def intern_resolved_tasks(self, intern_id: str) -> list[dict]:
        with self.database.connect() as connection:
            rows = connection.execute(
                """
                SELECT t.*, event.creado_en AS fecha_resolucion,
                    event.detalle_json AS detalle_resolucion_json
                FROM tickets AS t
                LEFT JOIN ticket_events AS event
                    ON event.event_id=(
                        SELECT MAX(candidate.event_id)
                        FROM ticket_events AS candidate
                        WHERE candidate.ticket_id=t.ticket_id
                            AND candidate.tipo='TAREA_COMPLETADA'
                    )
                WHERE t.asignado_a=? AND t.estado=?
                ORDER BY COALESCE(event.creado_en, t.actualizado_en) DESC
                """,
                (intern_id, TicketStatus.RESUELTO.value),
            ).fetchall()
        resolved_tasks = []
        for row in rows:
            task = self._public_ticket(dict(row))
            detail = (
                self.database.decode(row["detalle_resolucion_json"])
                if row["detalle_resolucion_json"]
                else {}
            )
            task["fecha_resolucion"] = (
                row["fecha_resolucion"] or row["actualizado_en"]
            )
            task["nota_resolucion"] = detail.get("nota")
            resolved_tasks.append(task)
        return resolved_tasks

    def update_intern_task(
        self, ticket_id: str, intern_id: str, note: str, escalate: bool
    ) -> dict:
        ticket = self.get_ticket(ticket_id)
        if ticket["asignado_a"] != intern_id:
            raise PermissionError("La tarea no está asignada a este practicante.")
        if ticket["estado"] not in {
            TicketStatus.PENDIENTE_PRACTICANTE.value,
            TicketStatus.EN_ATENCION.value,
        }:
            raise ValueError("La tarea no está pendiente ni en atención.")
        state = (
            TicketStatus.PENDIENTE_APROBACION_TUTOR
            if escalate
            else TicketStatus.RESUELTO
        )
        response = (
            "El practicante no pudo resolverlo y devolvió el ticket al tutor."
            if escalate
            else "La atención del practicante se registró como resuelta."
        )
        review_reason = (
            "El practicante escaló la atención y requiere que el tutor resuelva el caso."
            if escalate
            else None
        )
        with self.database.connect() as connection:
            connection.execute(
                """
                UPDATE tickets SET estado=?, motivo_revision=?, respuesta=?,
                    actualizado_en=?
                WHERE ticket_id=?
                """,
                (state.value, review_reason, response, self.now(), ticket_id),
            )
            self._event(
                connection,
                ticket_id,
                "TAREA_ESCALADA" if escalate else "TAREA_COMPLETADA",
                intern_id,
                {"nota": note},
            )
            self._notify_student(
                connection,
                ticket_id,
                "Atención actualizada",
                response,
            )
            self._notify_tutors(
                connection,
                ticket_id,
                "Ticket escalado por practicante",
                f"El practicante no pudo resolver el ticket {ticket_id}; "
                "requiere revisión y cierre del tutor.",
            )
        return self.get_ticket(ticket_id)

    def start_intern_task(self, ticket_id: str, intern_id: str) -> dict:
        ticket = self.get_ticket(ticket_id)
        if ticket["asignado_a"] != intern_id:
            raise PermissionError("La tarea no está asignada a este practicante.")
        if ticket["estado"] != TicketStatus.PENDIENTE_PRACTICANTE.value:
            raise ValueError("La tarea no está pendiente de atención.")
        response = "El practicante inició la atención presencial."
        with self.database.connect() as connection:
            connection.execute(
                """
                UPDATE tickets SET estado=?, respuesta=?, actualizado_en=?
                WHERE ticket_id=?
                """,
                (TicketStatus.EN_ATENCION.value, response, self.now(), ticket_id),
            )
            self._event(
                connection, ticket_id, "ATENCION_INICIADA", intern_id, {}
            )
            self._notify_student(
                connection,
                ticket_id,
                "Atención iniciada",
                f"El practicante inició la atención del ticket {ticket_id}.",
            )
        return self.get_ticket(ticket_id)
