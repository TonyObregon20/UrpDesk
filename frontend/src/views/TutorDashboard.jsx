import { useCallback, useEffect, useState } from "react";
import { api, formatDate } from "../api.js";
import {
  EmptyState,
  LoadingIndicator,
  LocationLabel,
  PriorityBadge,
  StatusBadge,
} from "../components.jsx";
import WebSources from "../components/WebSources.jsx";

function TutorTicketCard({ ticket, interns, onDecision, onResolve, busy }) {
  const [internId, setInternId] = useState(interns[0]?.id || "");
  const [priority, setPriority] = useState("");
  const [comment, setComment] = useState("");
  const [resolutionNote, setResolutionNote] = useState("");
  const escalatedByIntern = Boolean(ticket.nota_escalamiento);
  const articles = ticket.analisis?.documentacion?.articulos || [];
  const proposal = ticket.analisis?.propuesta_resolutor;
  const steps = proposal?.pasos_remotos || [];
  const webSources = proposal?.fuentes_web || [];
  const diagnosis = ticket.analisis?.diagnostico;

  function submit(approve) {
    onDecision(ticket.ticket_id, {
      aprobar_visita: approve,
      practicante_id: approve ? internId : null,
      prioridad: priority || null,
      comentario: comment || null,
    });
  }

  return (
    <article className="ticket-card">
      <div className="ticket-topline">
        <span className="ticket-id">{ticket.ticket_id}</span>
        <div>
          <PriorityBadge priority={ticket.prioridad} />{" "}
          <StatusBadge status={ticket.estado} />
        </div>
      </div>
      <h3>{ticket.asunto}</h3>
      <p>{ticket.descripcion}</p>
      <div className="ticket-meta">
        <span className="meta-item">
          Docente: {ticket.solicitante_nombre || ticket.solicitante_id}
        </span>
        <span className="meta-item">
          Recibido: {formatDate(ticket.creado_en)}
        </span>
      </div>
      <div className="ticket-meta">
        <span className="meta-item">
          <LocationLabel location={ticket.ubicacion} />
        </span>
        <span className="meta-item">{ticket.categoria || "Sin categoría"}</span>
      </div>
      <div className="analysis-box">
        <h4>Motivo de revisión del tutor</h4>
        <p>
          {ticket.motivo_revision ||
            "El agente recomienda revisión del tutor."}
        </p>
        {ticket.error_procesamiento && (
          <p>
            <strong>Fallo de procesamiento:</strong>{" "}
            {ticket.error_procesamiento}
          </p>
        )}
        <p>
          <strong>Diagnóstico:</strong>{" "}
          {diagnosis?.resumen || "Sin datos disponibles"}
          {diagnosis?.es_simulado && " · Simulado"}
        </p>
        {steps.length > 0 && (
          <div>
            <h4>Pasos remotos sugeridos</h4>
            <ul>
              {steps.map((step, index) => (
                <li key={`${ticket.ticket_id}-step-${index}`}>{step}</li>
              ))}
            </ul>
          </div>
        )}
        {articles.length > 0 && (
          <div className="analysis-sources">
            <h4>Fuentes consultadas</h4>
            <ul>
              {articles.map((article) => (
                <li key={article.id}>
                  {article.id} — {article.titulo}
                </li>
              ))}
            </ul>
          </div>
        )}
        <WebSources
          sources={webSources}
          searchEntryPoint={proposal?.search_entry_point}
        />
      </div>
      <div className="ticket-form approval-controls">
        {escalatedByIntern ? (
          <>
            <div className="analysis-box">
              <h4>Nota del practicante</h4>
              <p>{ticket.nota_escalamiento}</p>
            </div>
            <div className="form-field">
              <label htmlFor={`resolution-${ticket.ticket_id}`}>
                Resolución del tutor
              </label>
              <textarea
                id={`resolution-${ticket.ticket_id}`}
                minLength={3}
                maxLength={1500}
                placeholder="Describe cómo resolviste el caso."
                value={resolutionNote}
                onChange={(event) => setResolutionNote(event.target.value)}
                disabled={busy}
              />
            </div>
            <div className="ticket-actions">
              <button
                className="button button-primary button-small"
                type="button"
                disabled={busy || resolutionNote.trim().length < 3}
                onClick={() =>
                  onResolve(ticket.ticket_id, resolutionNote.trim())
                }
              >
                Cerrar como resuelto
              </button>
            </div>
          </>
        ) : (
          <>
            <div className="form-row">
              <div className="form-field">
                <label htmlFor={`intern-${ticket.ticket_id}`}>
                  Asignar practicante
                </label>
                <select
                  id={`intern-${ticket.ticket_id}`}
                  value={internId}
                  onChange={(event) => setInternId(event.target.value)}
                  disabled={!interns.length || busy}
                >
                  {interns.length ? (
                    interns.map((intern) => (
                      <option key={intern.id} value={intern.id}>
                        {intern.nombre}
                      </option>
                    ))
                  ) : (
                    <option value="">Primero registra un practicante</option>
                  )}
                </select>
              </div>
              <div className="form-field">
                <label htmlFor={`priority-${ticket.ticket_id}`}>
                  Ajustar prioridad (opcional)
                </label>
                <select
                  id={`priority-${ticket.ticket_id}`}
                  value={priority}
                  onChange={(event) => setPriority(event.target.value)}
                  disabled={busy}
                >
                  <option value="">
                    Mantener {ticket.prioridad || "sin definir"}
                  </option>
                  <option value="CRITICA">CRÍTICA</option>
                  <option value="ALTA">ALTA</option>
                  <option value="BAJA">BAJA</option>
                </select>
              </div>
            </div>
            <div className="form-field">
              <label htmlFor={`comment-${ticket.ticket_id}`}>Comentario</label>
              <input
                id={`comment-${ticket.ticket_id}`}
                className="decision-comment"
                maxLength={500}
                placeholder="Comentario para la trazabilidad"
                value={comment}
                onChange={(event) => setComment(event.target.value)}
                disabled={busy}
              />
            </div>
            <div className="ticket-actions">
              <button
                className="button button-primary button-small"
                type="button"
                disabled={!interns.length || busy}
                onClick={() => submit(true)}
              >
                Aprobar y asignar
              </button>
            </div>
          </>
        )}
      </div>
    </article>
  );
}

export default function TutorDashboard({
  csrfToken,
  showToast,
  onGenerateReport,
}) {
  const [tickets, setTickets] = useState([]);
  const [interns, setInterns] = useState([]);
  const [loading, setLoading] = useState(true);
  const [loadError, setLoadError] = useState("");
  const [busyTicket, setBusyTicket] = useState(null);

  const refresh = useCallback(async () => {
    setLoading(true);
    setLoadError("");
    try {
      const [pendingTickets, availableInterns] = await Promise.all([
        api("/tutors/pending", {}, csrfToken),
        api("/interns", {}, csrfToken),
      ]);
      setTickets(pendingTickets);
      setInterns(availableInterns);
    } catch (error) {
      setLoadError(error.message);
    } finally {
      setLoading(false);
    }
  }, [csrfToken]);

  useEffect(() => {
    refresh();
  }, [refresh]);

  async function submitDecision(ticketId, request) {
    setBusyTicket(ticketId);
    try {
      await api(
        `/tickets/${encodeURIComponent(ticketId)}/tutor-decision`,
        { method: "POST", body: JSON.stringify(request) },
        csrfToken,
      );
      showToast("Visita aprobada y tarea asignada.");
      await refresh();
    } catch (error) {
      showToast(error.message, true);
    } finally {
      setBusyTicket(null);
    }
  }

  async function resolveEscalatedTicket(ticketId, nota) {
    setBusyTicket(ticketId);
    try {
      await api(
        `/tickets/${encodeURIComponent(ticketId)}/tutor-resolve-escalation`,
        { method: "POST", body: JSON.stringify({ nota }) },
        csrfToken,
      );
      showToast("Ticket cerrado como resuelto.");
      await refresh();
    } catch (error) {
      showToast(error.message, true);
    } finally {
      setBusyTicket(null);
    }
  }

  return (
    <>
      <div className="page-heading">
        <div>
          <span className="page-kicker">PANEL DEL TUTOR</span>
          <h1>Revisión de solicitudes</h1>
          <p>
            Evalúa la recomendación de los agentes, prioriza la atención y
            asigna las visitas presenciales.
          </p>
        </div>
        <div className="ticket-actions">
          <button
            className="button button-secondary"
            type="button"
            onClick={onGenerateReport}
          >
            Generar reporte
          </button>
          <button
            className="button button-secondary"
            type="button"
            onClick={refresh}
          >
            Actualizar lista
          </button>
        </div>
      </div>
      <div className="summary-grid">
        <article className="summary-card">
          <span className="summary-icon amber">!</span>
          <div>
            <strong>{loading ? "—" : tickets.length}</strong>
            <span>Pendientes de revisión</span>
          </div>
        </article>
        <article className="summary-card">
          <span className="summary-icon blue">AI</span>
          <div>
            <strong>IA + tutor</strong>
            <span>Decisión con supervisión humana</span>
          </div>
        </article>
        <article className="summary-card">
          <span className="summary-icon">✓</span>
          <div>
            <strong>Asignación</strong>
            <span>Elige al practicante disponible</span>
          </div>
        </article>
      </div>
      <div className="approval-list">
        {loading ? (
          <LoadingIndicator>Cargando solicitudes…</LoadingIndicator>
        ) : loadError ? (
          <EmptyState
            title="No se pudieron cargar las solicitudes"
            message={loadError}
          />
        ) : tickets.length ? (
          tickets.map((ticket) => (
            <TutorTicketCard
              key={ticket.ticket_id}
              ticket={ticket}
              interns={interns}
              busy={busyTicket === ticket.ticket_id}
              onDecision={submitDecision}
              onResolve={resolveEscalatedTicket}
            />
          ))
        ) : (
          <EmptyState
            title="Todo al día"
            message="No hay tickets esperando revisión."
          />
        )}
      </div>
    </>
  );
}
