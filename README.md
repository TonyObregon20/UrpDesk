# URPDesk — Mesa de Ayuda Universitaria

Aplicación para reportar y atender problemas técnicos en laboratorios. El
backend conserva los tickets y coordina agentes de IA; las decisiones de
prioridad y las visitas presenciales siguen sujetas a reglas y revisión humana.

## 1. Cómo ejecutar la aplicación

Requisitos: Python 3.11 o posterior, Node.js 20.19+ (o 22.12+) y una clave de
Gemini API para procesar tickets.

### Backend

Desde la carpeta raíz del proyecto, prepara el entorno:

```bash
python3 -m venv .venv
source .venv/bin/activate
pip install -r requirements.txt
cp .env.example .env
```

Edita `.env` y configura `GEMINI_API_KEY`. Para desarrollo local puedes usar
SQLite asignando `DATABASE_URL=./support.db`. Si prefieres PostgreSQL, configura
`DATABASE_URL` con la conexión a una base existente.
Las marcas de tiempo se almacenan y muestran en la zona horaria de Perú
(`America/Lima`); al iniciar, los timestamps existentes en UTC se convierten
manteniendo el mismo instante.

Inicia FastAPI desde la raíz del proyecto:

```bash
source .venv/bin/activate
python -m uvicorn backend.app.main:app --reload
```

La API queda en `http://127.0.0.1:8000`; su documentación interactiva está en
`http://127.0.0.1:8000/docs` y el estado del servicio en
`http://127.0.0.1:8000/health`.

### Frontend

En otra terminal, instala dependencias e inicia Vite:

```bash
cd frontend
npm install
npm run dev
```

Abre `http://127.0.0.1:5173/`. Vite reenvía las solicitudes de la interfaz a
FastAPI en el puerto `8000`. Para compilar la interfaz, ejecuta `npm run build`
desde `frontend/`.

## 2. Flujo del ticket y función de los agentes

1. **Reporte:** el docente o estudiante registra el problema, su descripción y,
   si aplica, la ubicación y el código del equipo. La API valida la sesión y
   los permisos, guarda el ticket como `INVESTIGANDO` y registra un identificador
   de trazabilidad (`trace_id`).
2. **Clasificación — Gemini:** el coordinador pide a Gemini que identifique la
   categoría y evalúe señales como equipos afectados o bloqueo de actividad.
   Esta clasificación es una sugerencia de análisis, no autoriza acciones.
3. **Investigación en paralelo:**
   - **Agente documental (`KnowledgeAgent`):** busca coincidencias en la base
     local de guías y devuelve hasta tres artículos relevantes.
   - **Agente de diagnóstico (`DiagnosticsAgent`):** consulta los datos locales
     asociados al salón y al equipo. Son fixtures simulados, no telemetría real.
4. **Propuesta de resolución — `ResolutionAgent`:** Gemini combina el reporte,
   la clasificación, las guías y el diagnóstico para proponer instrucciones
   remotas y, si corresponde, recomendar atención presencial. Si no hay una
   guía local relevante, puede usar Google Search grounding y adjuntar fuentes.
   Los agentes solo recomiendan: no reparan equipos ni ejecutan acciones.
5. **Reglas y ruta del ticket — `TicketOrchestrator` y `policy.py`:** el backend
   calcula la prioridad y aplica las reglas de seguridad. Si hay pasos remotos
   seguros y fuentes verificables, el ticket pasa a `ESPERANDO_USUARIO` para que
   quien reportó pruebe la orientación. Riesgos físicos, acciones sensibles,
   ausencia de pasos remotos o falta de fuentes verificables requieren revisión
   del tutor y dejan el ticket en `PENDIENTE_APROBACION_TUTOR`.
6. **Confirmación o revisión:** si el solicitante confirma que se resolvió, el
   ticket pasa a `RESUELTO`. Si el problema continúa, vuelve a la bandeja del
   tutor (`PENDIENTE_APROBACION_TUTOR`).
7. **Decisión del tutor:** el tutor revisa el análisis y aprueba o rechaza la
   visita. Si la aprueba, asigna un practicante y el estado pasa a
   `PENDIENTE_PRACTICANTE`; si la rechaza, queda `ESCALADO` para seguimiento
   manual.
8. **Atención del practicante:** el practicante inicia la tarea (`EN_ATENCION`)
   y registra una nota al terminar. Si la atención resuelve el problema, queda
   `RESUELTO`; si necesita seguimiento, puede escalarlo. El sistema guarda los
   eventos y envía notificaciones durante el proceso.

La clasificación, la búsqueda documental, el diagnóstico y la resolución
registran su estado y duración asociados al `trace_id`. Si falla la
investigación automática o se supera el límite (60 segundos por defecto,
configurable con `AGENT_INVESTIGATION_TIMEOUT_SECONDS`), el ticket se conserva y
se envía al tutor para revisión manual.

## 3. Archivos del backend 

| Archivo | Qué hace y para qué está |
|---|---|
| `__init__.py` | Marca `backend.app` como paquete de Python para poder importar sus módulos. |
| `agents.py` | Define el cliente de Gemini, los agentes de clasificación, documentación, diagnóstico y resolución, y el coordinador que ejecuta la investigación. |
| `auth.py` | Valida sesiones y roles, protege rutas y contiene las funciones para crear y verificar hashes de contraseñas. |
| `config.py` | Lee y valida la configuración del entorno, como la clave/modelo de Gemini, la base de datos y el límite de tiempo de los agentes. |
| `database.py` | Abre conexiones SQLite o PostgreSQL, crea las tablas y proporciona utilidades comunes de persistencia. |
| `main.py` | Crea la aplicación FastAPI y expone las rutas para autenticación, tickets, tutores, practicantes, notificaciones y reportes. |
| `migrate_sqlite_to_postgres.py` | Copia los datos de `support.db` a una base PostgreSQL vacía; no modifica el archivo SQLite original. |
| `orchestrator.py` | Coordina el ciclo de vida del ticket: ejecuta agentes, aplica reglas, guarda estados y eventos, y gestiona decisiones, asignaciones y notificaciones. |
| `policy.py` | Implementa reglas deterministas de prioridad y detecta reportes que requieren inspección física o revisión sensible. |
| `schemas.py` | Define y valida los modelos de datos de la API, tickets, estados, resultados de agentes, eventos y decisiones. |

`__pycache__/` también puede aparecer en esa carpeta: contiene archivos
temporales generados por Python y no es código fuente que haya que editar.


