# Mesa de Ayuda Universitaria

MVP académico para gestionar tickets de soporte en laboratorios de ingeniería.
El flujo usa Gemini para clasificar y proponer una resolución; reglas del backend
aplican la prioridad y un tutor debe autorizar las visitas presenciales. Los
practicantes ven y actualizan únicamente las tareas que se les asignaron, y
pueden consultar su historial de tareas resueltas.

## Arquitectura

- **Estructura**:
  - `frontend/src/`: interfaz React por vistas y componentes.
  - `frontend/`: Vite, estilos y recursos del frontend.
  - `backend/app/`: API FastAPI, autenticación, reglas y persistencia.
  - `backend/data/`: base de conocimientos y diagnósticos simulados.
  - `tests/`: pruebas del backend y del flujo integrado.
- **Interfaz web**: React presenta paneles adaptables por rol. Vite sirve el
  frontend durante desarrollo y FastAPI sirve `frontend/dist/` en producción.
  Swagger sigue disponible en `/docs` para explorar y depurar la API.
- **Agente principal (`CoordinatorAgent`)**: invoca la clasificación, coordina
  dos subagentes en paralelo y envía sus hallazgos al resolutor.
- **Agente documental (`KnowledgeAgent`)**: busca primero en manuales locales
  curados por coincidencias relevantes; si no encuentra artículos, el resolutor
  habilita Google Search grounding y muestra fuentes web verificables. El
  diagnóstico simulado también comprueba que el tipo de problema coincida.
- **Agente de diagnóstico (`DiagnosticsAgent`)**: consulta fixtures locales de
  solo lectura. Los resultados están marcados como simulados.
- **Agente resolutor (`ResolutionAgent`)**: Gemini combina los hallazgos y
  recomienda pasos remotos o visita; el solicitante confirma si los pasos
  resolvieron el problema y, si no, el ticket vuelve a la bandeja del tutor.
- **Atención remota primero**: una visita sugerida para después de probar pasos
  seguros no bloquea la respuesta del solicitante. Riesgos físicos, acciones
  sensibles, ausencia de pasos remotos o falta de fuentes verificables pasan
  directamente a revisión del tutor.
- **Fallo de IA**: si la investigación automática falla, el ticket queda en la
  bandeja del tutor con el error de procesamiento visible para soporte; los
  tickets fallidos que ya estaban escalados se recuperan al iniciar la app.
- **Contratos**: `KnowledgeAgent` y `DiagnosticsAgent` devuelven modelos
  validados; `CoordinatorAgent` consolida una salida tipada. Las llamadas a
  Gemini incluyen métricas de tokens cuando el proveedor las devuelve.
- **Trazabilidad**: cada etapa registra estado y duración asociada al `trace_id`;
  la investigación registra además duración total y error final si falla.
- **Patrones**: `LanguageModel` actúa como puerto de proveedor y `GeminiClient`
  como adaptador. `CoordinatorAgent` orquesta el flujo; `TicketOrchestrator`
  gestiona persistencia, políticas y ciclo de vida del ticket; FastAPI expone
  los casos de uso. Un doble del puerto permite probar el flujo sin llamar a Gemini.
- **Política de prioridad**: el backend determina `CRITICA`, `ALTA` o `BAJA`;
  la IA no puede omitir estas reglas.
- **Precedencia ante desacuerdos**: las reglas deterministas de prioridad y
  seguridad prevalecen sobre la sugerencia de Gemini; si se detecta una visita
  física o acción sensible, el caso queda pendiente de aprobación humana.
- **Backend**: API y lógica de negocio en `backend/app/`; datos locales curados
  en `backend/data/`.
- **Persistencia**: PostgreSQL almacena tickets, cuentas, sesiones,
  notificaciones y eventos de auditoría. SQLite sigue disponible para pruebas.
- **API**: FastAPI expone los flujos de alumno, tutor y practicante.

### Problema y actores (R1)

Alumnos y docentes necesitan reportar fallos de PCs y software en laboratorios;
el tutor debe decidir si autoriza una visita y asigna un practicante. Los
practicantes requieren una bandeja con ubicación, equipo y estado de sus tareas.
El MVP usa datos de diagnóstico simulados, una base documental pequeña y Gemini
como servicio externo. Las cuentas autenticadas usan usuario y contraseña; los
tokens de demostración solo se habilitan en desarrollo y pruebas.

**Requisitos funcionales**

- RF-01: el alumno o docente autenticado puede crear tickets y consultar solo los propios.
- RF-02: el agente clasifica el ticket, consulta las fuentes especializadas y genera una propuesta.
- RF-03: el tutor puede revisar el análisis, aprobar o rechazar visitas y asignar practicantes.
- RF-04: el practicante puede consultar las tareas asignadas, registrar el resultado, revisar tareas resueltas y escalar incidencias.
- RF-05: el sistema conserva el estado, las notificaciones y los eventos de seguimiento del ticket.
- RF-06: el solicitante puede confirmar una resolución remota o pedir revisión del tutor si continúa el problema.

**Restricciones y límites**

- Los diagnósticos son fixtures simulados de solo lectura y no representan telemetría real.
- Gemini recibe asunto, descripción y ubicación para clasificar; el resolutor
  recibe asunto, descripción y contexto técnico. Google Search solo se habilita
  si no hay guía local relevante. No incluyas credenciales ni datos confidenciales
  en tickets.
- La IA recomienda; no ejecuta reparaciones ni asigna tareas. Las visitas y acciones sensibles requieren aprobación del tutor.
- La disponibilidad y el tiempo de respuesta de la clasificación y resolución dependen de Gemini y de la conexión externa.
- Google Search grounding puede añadir consumo del servicio y solo se usa cuando la base local no devuelve una guía relevante.
- El flujo de agentes tiene un límite total configurable mediante `AGENT_INVESTIGATION_TIMEOUT_SECONDS` (por defecto, 60 segundos); al vencer, se conserva y escala el ticket.

### Diagramas de arquitectura (sección 8)

**Contexto**

```mermaid
flowchart LR
  Student[Alumno o docente] -->|Crea y consulta tickets| System[Mesa de Ayuda]
  Tutor[Tutor] -->|Revisa, aprueba y asigna| System
  Intern[Practicante] -->|Consulta y actualiza tareas| System
  System -->|Clasifica y propone solución| Gemini[Gemini API]
  System -->|Busca manuales| KB[Base documental local]
  System -->|Consulta estado simulado| Diagnostics[Diagnóstico local]
  System -->|Guarda tickets y trazas| DB[(PostgreSQL)]
```

**Componentes**

```mermaid
flowchart TB
  API[FastAPI / API y control de roles] --> Coordinator[CoordinatorAgent]
  Coordinator --> Classify[Clasificación Gemini]
  Coordinator --> Knowledge[KnowledgeAgent]
  Coordinator --> Diagnostic[DiagnosticsAgent]
  Coordinator --> Resolver[ResolutionAgent]
  Knowledge --> KB[knowledge_base.json]
  Diagnostic --> Fixture[diagnostics.json - solo lectura]
  Classify --> Gemini[GeminiClient]
  Resolver --> Gemini
  Resolver -->|Solo si no hay guía local| Search[Google Search grounding]
  Coordinator --> Policy[Reglas de prioridad y aprobación]
  API --> Orchestrator[TicketOrchestrator]
  Orchestrator --> DB[(PostgreSQL: tickets y eventos)]
```

**Secuencia: ticket de laboratorio que requiere visita**

```mermaid
sequenceDiagram
  actor Alumno
  participant API as FastAPI
  participant Coord as Agente principal
  participant KB as Agente documental
  participant Diag as Agente diagnóstico
  participant Res as Agente resolutor
  participant Tutor
  participant Practicante
  participant DB as PostgreSQL
  Alumno->>API: Envía ticket y ubicación
  API->>DB: Registra ticket y trace_id
  API->>Coord: Procesa solicitud
  Coord->>Coord: Clasifica con Gemini
  par Investigación paralela
    Coord->>KB: Busca guía local
    KB-->>Coord: Artículos encontrados
  and
    Coord->>Diag: Consulta equipo/salón
    Diag-->>Coord: Estado disponible o sin datos
  end
  Coord->>Res: Combina clasificación y hallazgos
  Res-->>Coord: Solución y recomendación presencial
  Coord->>DB: Guarda resultados y espera aprobación
  Tutor->>API: Aprueba y asigna practicante
  API->>DB: Registra asignación
  Practicante->>API: Inicia y completa tarea
  API->>DB: Guarda nota y estado final
```

**Despliegue**

```mermaid
flowchart LR
  subgraph Equipo local
    Browser[Navegador] --> UI[React compilado / FastAPI]
    UI --> API[API FastAPI]
    Swagger[Swagger UI] --> API
    API --> PostgreSQL[(PostgreSQL local)]
    API --> Files[Archivos JSON de conocimiento y fixtures]
  end
  API -->|HTTPS: generación JSON| Gemini[Google Gemini API]
```

### Decisiones y atributos de calidad (R10)

- Se eligió una API modular con orquestación explícita en lugar de LangGraph:
  reduce dependencias y hace visible el flujo del prototipo. LangGraph sería
  una alternativa si se necesitan checkpoints durables y reanudación compleja.
- PostgreSQL centraliza los datos relacionales y permite conexiones concurrentes;
  SQLite se conserva para las pruebas automatizadas.
- **Modificabilidad:** estímulo: cambiar proveedor LLM; contexto: configuración
  y código de agentes; respuesta: se reemplaza `GeminiClient`, manteniendo los
  contratos; medida: pruebas de orquestación pasan con otro adaptador.
- **Confiabilidad:** estímulo: timeout o salida inválida de Gemini; contexto:
  procesamiento de ticket; respuesta: guardar el ticket, registrar error y
  escalar; medida: 100% de fallos simulados dejan ticket visible como `ESCALADO`.
- **Seguridad:** estímulo: ticket pide una visita o acción sensible; contexto:
  cualquier ticket; respuesta: se pausa hasta aprobación del tutor y nunca se
  ejecuta una acción sobre equipos; medida: 0 visitas asignadas sin aprobación.
- **Observabilidad:** estímulo: investigar una decisión; contexto: ticket
  procesado; respuesta: consultar eventos asociados a `trace_id`; medida: cada
  ticket registra recepción, estado y duración de cada etapa del agente, además
  del resultado o error final.
- **Rendimiento:** estímulo: ticket que requiere documentación y diagnóstico;
  contexto: componentes locales disponibles; respuesta: ambas búsquedas corren
  concurrentemente; medida: registrar duración por etapa y duración total, y
  verificar que ambas búsquedas se inicien concurrentemente.

**Evidencia automatizada**

| Atributo/escenario | Verificación |
|---|---|
| Modificabilidad: sustituir el proveedor por un doble de prueba | `test_coordinator_passes_typed_results_and_records_stage_timings` |
| Confiabilidad: proveedor inválido o límite vencido | `test_gemini_client_rejects_malformed_json`, `test_ai_failure_keeps_ticket_and_escalates_with_visible_error`, `test_investigation_deadline_escalates_ticket_and_records_timeout` |
| Seguridad: el texto requiere visita aunque Gemini sugiera pasos remotos | `test_physical_failure_requires_tutor_even_if_ai_suggests_remote_steps` |
| Observabilidad: etapas, `trace_id`, duración y tokens disponibles | `test_ticket_requires_tutor_approval_and_is_assigned`, `test_gemini_client_records_provider_token_usage` |
| Rendimiento: ramas documental y diagnóstica concurrentes | `test_coordinator_runs_documentation_and_diagnostics_concurrently` |

Verificación local: `python -m pytest -q` terminó con **19 pruebas aprobadas**.
Los tiempos por etapa y el total se guardan en eventos; tokens de entrada/salida
se guardan cuando Gemini los devuelve. No se calcula costo monetario porque
depende del modelo y de la tarifa vigente. Las pruebas usan dobles deterministas
y no llaman a Gemini: comparan contratos y reglas de seguridad, no la redacción
exacta del modelo. Para evaluar variabilidad antes de la exposición, ejecutar
varias veces un conjunto fijo de tickets sintéticos, registrar modelo, decisión,
latencia y tokens, y revisar manualmente la clasificación y la recomendación.
Las pruebas automatizadas no consultan Gemini ni envían tickets reales.

## Requisitos

Python 3.11 o posterior, Node.js 20.19+ (o 22.12+) y una clave de Gemini API.

```bash
python3 -m venv .venv
source .venv/bin/activate
pip install -r requirements.txt
cp .env.example .env
```

Edita `.env` y coloca tu clave en `GEMINI_API_KEY`. La aplicación carga las
variables de ese archivo al iniciar. Configura `DATABASE_URL` con la conexión a
la base `urpdesk` que creaste en Postgres.app. Postgres.app permite conexiones
locales sin contraseña por defecto (`trust`), por eso el ejemplo no incluye una.
`\password` asigna una contraseña al rol, pero no activa por sí sola su
verificación. Antes de permitir conexiones desde la red o usar producción,
configura autenticación `scram-sha-256`; en ese caso agrega la contraseña a la URL
y codifica sus caracteres especiales como URL encoding.

Para copiar los datos existentes de `support.db` a PostgreSQL, ejecuta una sola
vez:

```bash
python -m backend.app.migrate_sqlite_to_postgres
```

La migración copia cuentas, tickets, eventos, sesiones y notificaciones en una
transacción. Solo continúa si las tablas destino están vacías, actualiza sus
secuencias y no modifica `support.db`. Luego inicia la aplicación; al tener
`DATABASE_URL` configurada, utilizará PostgreSQL. Conserva el archivo SQLite
como respaldo hasta verificar la aplicación.

### Desarrollo

En una terminal, activa el entorno Python e inicia el backend:

```bash
source .venv/bin/activate
python -m uvicorn backend.app.main:app --reload
```

`AGENT_INVESTIGATION_TIMEOUT_SECONDS` controla el límite total de procesamiento
de los agentes y acepta valores de 1 a 300 segundos.

En otra terminal, inicia el servidor de desarrollo React:

```bash
cd frontend
npm install
npm run dev
```

Abre `http://127.0.0.1:5173/`. Vite reenvía las solicitudes de API a FastAPI en
el puerto `8000`; no se necesita configurar CORS. La documentación interactiva
está en `http://127.0.0.1:8000/docs` y la comprobación de salud en
`http://127.0.0.1:8000/health`.

### Compilación y ejecución integrada

Para compilar React y servirlo desde FastAPI en el puerto `8000`:

```bash
cd frontend
npm install
npm run build
cd ..
source .venv/bin/activate
python -m uvicorn backend.app.main:app --reload
```

FastAPI sirve la carpeta `frontend/dist/` y crea las tablas si no existen en la
base configurada.

## Tokens locales de demostración

En desarrollo, inicia sesión con el token local del tutor y abre **Administrar
usuarios** para crear alumnos/docentes, tutores o practicantes. El tutor puede
restablecer contraseñas y desactivar/reactivar cuentas; desactivar una cuenta
revoca sus sesiones y el sistema no permite desactivar al último tutor activo.
Las cuentas nuevas ingresan con usuario y contraseña; no hay registro público.
Las contraseñas se guardan como hashes y no se muestran después de crearlas.

Los siguientes tokens están disponibles únicamente en `APP_ENV=development` o
`APP_ENV=test`; se envían en la API como `Authorization: Bearer <token>`:

| Rol | Token local | Identidad |
|---|---|---|
| Estudiante | `student-demo-token` | `STU-DEMO` |
| Tutor | `tutor-demo-token` | `TUT-104` |
| Practicante | `intern-018-demo-token` | `PRAC-018` |
| Practicante | `intern-019-demo-token` | `PRAC-019` |

También se puede autenticar una cuenta creada en la interfaz con
`POST /auth/login` (`username` y `password`). El endpoint establece una cookie
de sesión `HttpOnly`, que vence por defecto a las 12 horas
(`SESSION_TTL_HOURS`, configurable entre 1 y 168). Al recargar, la interfaz
consulta `/auth/session` y restaura el panel si la sesión sigue vigente. La
cookie de sesión no es accesible desde JavaScript; las operaciones de escritura
también validan un token CSRF. La sesión se guarda en la base de datos configurada (PostgreSQL al definir
`DATABASE_URL`) para permitir expiración y revocación en servidor. `GET /users`,
`POST /users`, `GET /interns` y
`GET /reports/tickets.csv` requieren rol de tutor.

Los cambios importantes de tickets generan notificaciones dentro del sistema.
El panel las consulta cada 30 segundos y permite marcarlas como leídas.
El reporte CSV admite filtros opcionales, por ejemplo:
`/reports/tickets.csv?desde=2026-01-01&estado=RESUELTO&origen=local&modalidad=remoto`.
El CSV incluye docente, fecha de creación y resolución, fuentes consultadas,
pasos remotos y si se resolvió con instrucciones o por atención del practicante.
`origen` acepta `local` o `internet`; `modalidad` acepta `remoto` o `practicante`.

### Configuración para producción

Antes de desplegar:

1. Define `APP_ENV=production`. En este modo los tokens de demostración quedan
   deshabilitados y no se aceptan como credenciales.
2. Para una base de datos nueva, define temporalmente
   `INITIAL_TUTOR_USERNAME`, `INITIAL_TUTOR_PASSWORD` (mínimo 10 caracteres) y
   opcionalmente `INITIAL_TUTOR_NAME`. La aplicación crea esa cuenta una sola vez
   si no hay un tutor activo. Después de iniciar, elimina la contraseña inicial
   del entorno de despliegue.
3. Usa una clave Gemini propia, configura `SESSION_TTL_HOURS` y sirve la
   aplicación detrás de HTTPS.

`.env.example` solo contiene marcadores; no coloques claves reales en ese archivo.

## Flujo de prueba manual

1. Crea un ticket como estudiante en `POST /tickets`.
2. Si el ticket espera respuesta, prueba la orientación y confirma el resultado con `POST /tickets/{ticket_id}/feedback`.
3. Si no se resolvió, revisa `GET /tutors/pending` como tutor.
4. Aprueba y asigna mediante `POST /tickets/{ticket_id}/tutor-decision`.
5. Consulta `GET /intern/tasks` como practicante.
6. Inicia la tarea y luego usa `POST /intern/tasks/{ticket_id}/complete`; las tareas resueltas aparecen en `GET /intern/tasks/resolved`.
7. Revisa auditoría con `GET /tickets/{ticket_id}/events`.

Ejemplo de ticket:

```json
{
  "solicitante_id": "STU-DEMO",
  "rol_solicitante": "estudiante",
  "ubicacion": {
    "edificio": "Pabellon B",
    "salon": "B-204",
    "codigo_pc": "PC-08"
  },
  "asunto": "La PC-08 no enciende",
  "descripcion": "La PC-08 del laboratorio no enciende durante la practica."
}
```

## Seguridad y alcance

- Los roles y tokens permiten demostrar autorización a nivel de API; los tokens
  de demostración solo se habilitan en desarrollo/pruebas y no sustituyen un
  proveedor de identidad real.
- Las sesiones caducan y se revocan al cerrar sesión, restablecer contraseña o
  desactivar una cuenta. En producción, elimina las credenciales de bootstrap
  después de crear el primer tutor y protege el tráfico con HTTPS.
- Ningún agente puede ejecutar comandos ni modificar equipos o cuentas.
- Las recomendaciones de visita o acción sensible se pausan para aprobación.
- Los datos de diagnóstico incluidos son simulados; deben reemplazarse por
  integraciones institucionales autorizadas antes de usar datos reales.
- Los tickets se envían a Gemini para clasificación y resolución. No incluyas
  contraseñas, datos personales innecesarios ni información confidencial.
- La búsqueda web de respaldo también envía una consulta técnica a Google; se
  excluye la ubicación del prompt de resolución y se instruye al modelo a no
  usar identificadores ni datos personales en sus consultas.
- Un fallo de Gemini deja el ticket registrado y lo escala con el error visible.

## Pruebas

```bash
python -m pytest
```
