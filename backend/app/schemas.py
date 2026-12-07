from enum import StrEnum
from typing import Any, Generic, Literal, TypeVar
from urllib.parse import urlsplit

from pydantic import BaseModel, ConfigDict, Field, field_validator

ModelOutput = TypeVar("ModelOutput")


class Priority(StrEnum):
    CRITICA = "CRITICA"
    ALTA = "ALTA"
    BAJA = "BAJA"


class TicketStatus(StrEnum):
    INVESTIGANDO = "INVESTIGANDO"
    PENDIENTE_APROBACION_TUTOR = "PENDIENTE_APROBACION_TUTOR"
    PENDIENTE_PRACTICANTE = "PENDIENTE_PRACTICANTE"
    EN_ATENCION = "EN_ATENCION"
    ESPERANDO_USUARIO = "ESPERANDO_USUARIO"
    RESUELTO = "RESUELTO"
    ESCALADO = "ESCALADO"


class Location(BaseModel):
    edificio: str | None = Field(default=None, max_length=100)
    salon: str | None = Field(default=None, max_length=100)
    codigo_pc: str | None = Field(default=None, max_length=40)


class TicketCreate(BaseModel):
    model_config = ConfigDict(str_strip_whitespace=True)

    solicitante_id: str = Field(min_length=2, max_length=40)
    rol_solicitante: str = Field(default="estudiante", max_length=40)
    ubicacion: Location = Field(default_factory=Location)
    asunto: str = Field(min_length=4, max_length=160)
    descripcion: str = Field(min_length=10, max_length=4000)


class TicketClassification(BaseModel):
    categoria: str = Field(min_length=2, max_length=80)
    prioridad_sugerida: Priority
    motivo: str = Field(min_length=4, max_length=500)
    afecta_varios_equipos: bool
    bloquea_trabajo: bool
    actividad_academica_en_curso: bool


class KnowledgeArticle(BaseModel):
    id: str = Field(min_length=1, max_length=80)
    titulo: str = Field(min_length=1, max_length=200)
    contenido: str = Field(min_length=1, max_length=4000)


class KnowledgeResult(BaseModel):
    articulos: list[KnowledgeArticle] = Field(default_factory=list, max_length=3)
    fuente: Literal["base_local_curada"] = "base_local_curada"


class WebSource(BaseModel):
    title: str = Field(min_length=1, max_length=300)
    url: str = Field(min_length=1, max_length=2000)

    @field_validator("url")
    @classmethod
    def require_http_url(cls, value: str) -> str:
        parsed = urlsplit(value)
        if parsed.scheme not in {"http", "https"} or not parsed.netloc:
            raise ValueError("La fuente web debe usar una URL HTTP o HTTPS.")
        return value


class DiagnosticsResult(BaseModel):
    estado: str = Field(min_length=1, max_length=80)
    resumen: str = Field(min_length=1, max_length=1000)
    es_simulado: bool


class ModelTokenUsage(BaseModel):
    model_config = ConfigDict(populate_by_name=True)

    prompt_tokens: int | None = Field(default=None, ge=0, alias="promptTokenCount")
    response_tokens: int | None = Field(default=None, ge=0, alias="candidatesTokenCount")


class ModelCallResult(BaseModel, Generic[ModelOutput]):
    result: ModelOutput
    usage: ModelTokenUsage | None = None
    grounding_sources: list[WebSource] = Field(default_factory=list)
    search_entry_point: str | None = Field(default=None, max_length=20000)


AgentName = Literal["clasificacion", "documentacion", "diagnostico", "resolucion"]


class AgentStageEvent(BaseModel):
    trace_id: str | None = None
    agente: AgentName
    estado: Literal["completado", "fallido"]
    duracion_ms: int = Field(ge=0)
    prompt_tokens: int | None = Field(default=None, ge=0)
    response_tokens: int | None = Field(default=None, ge=0)


class ResolutionProposal(BaseModel):
    requiere_atencion_presencial: bool
    motivo_presencial: str = Field(max_length=500)
    pasos_remotos: list[str] = Field(default_factory=list, max_length=8)
    respuesta_usuario: str = Field(min_length=4, max_length=2000)
    accion_sensible: bool = False
    fuentes_web: list[WebSource] = Field(default_factory=list, max_length=8)
    search_entry_point: str | None = Field(default=None, max_length=20000)


class AgentInvestigationResult(BaseModel):
    classification: TicketClassification
    documentation: KnowledgeResult
    diagnostics: DiagnosticsResult
    proposal: ResolutionProposal


class TutorDecision(BaseModel):
    aprobar_visita: bool
    practicante_id: str | None = Field(default=None, max_length=40)
    prioridad: Priority | None = None
    comentario: str | None = Field(default=None, max_length=500)


class InternUpdate(BaseModel):
    nota: str = Field(min_length=3, max_length=1500)
    escalar: bool = False


class TutorEscalationResolution(BaseModel):
    nota: str = Field(min_length=3, max_length=1500)


class ResolutionFeedback(BaseModel):
    solucionado: bool


class LoginRequest(BaseModel):
    username: str = Field(min_length=3, max_length=40)
    password: str = Field(min_length=1, max_length=128)

    @field_validator("username", mode="before")
    @classmethod
    def normalize_username(cls, value):
        return value.strip() if isinstance(value, str) else value


class DemoLoginRequest(BaseModel):
    role: str = Field(pattern=r"^(student|tutor|intern)$")
    token: str = Field(min_length=1, max_length=256)


class UserCreate(BaseModel):
    username: str = Field(min_length=3, max_length=40, pattern=r"^[a-zA-Z0-9._-]+$")
    nombre: str = Field(min_length=2, max_length=100)
    role: str = Field(pattern=r"^(student|tutor|intern)$")
    password: str = Field(min_length=10, max_length=128)

    @field_validator("username", "nombre", mode="before")
    @classmethod
    def normalize_identity(cls, value):
        return value.strip() if isinstance(value, str) else value


class PasswordReset(BaseModel):
    password: str = Field(min_length=10, max_length=128)


class UserStatusUpdate(BaseModel):
    activo: bool


class TicketView(BaseModel):
    ticket_id: str
    trace_id: str
    solicitante_id: str
    solicitante_nombre: str | None = None
    ubicacion: Location
    asunto: str
    descripcion: str
    categoria: str | None
    prioridad: Priority | None
    motivo_prioridad: str | None
    motivo_revision: str | None
    estado: TicketStatus
    requiere_atencion_presencial: bool | None
    respuesta: str | None
    orientacion_sugerida: str | None = None
    pasos_sugeridos: list[str] = Field(default_factory=list)
    fuentes_locales: list[KnowledgeArticle] = Field(default_factory=list)
    fuentes_web: list[WebSource] = Field(default_factory=list)
    search_entry_point: str | None = None
    error_procesamiento: str | None
    creado_en: str
    asignado_a: str | None


class InternResolvedTaskView(TicketView):
    fecha_resolucion: str
    nota_resolucion: str | None


class EventView(BaseModel):
    creado_en: str
    tipo: str
    actor_id: str
    detalle: dict[str, Any]


class TutorReviewView(TicketView):
    analisis: dict[str, Any]
    nota_escalamiento: str | None = None
