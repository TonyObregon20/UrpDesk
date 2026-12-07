import { useCallback, useEffect, useState } from "react";
import { api } from "../api.js";
import {
  EmptyState,
  LoadingIndicator,
  LocationLabel,
  PriorityBadge,
  StatusBadge,
} from "../components.jsx";
import TicketEvents from "../components/TicketEvents.jsx";
import WebSources from "../components/WebSources.jsx";

function StudentTicketCard({ ticket, csrfToken, onFeedback, busy }) {
  const suggestedSteps = ticket.pasos_sugeridos || [];
  const canRespond = ticket.estado === "ESPERANDO_USUARIO";
  const showGuidance = canRespond || ticket.estado === "ESCALADO";

  return (
    <article className="ticket-card">
      <div className="ticket-topline">
        <span className="ticket-id">{ticket.ticket_id}</span>
        <StatusBadge status={ticket.estado} />
      </div>
      <h3>{ticket.asunto}</h3>
      <p>{ticket.respuesta || ticket.descripcion}</p>
      <div className="ticket-meta">
        <PriorityBadge priority={ticket.prioridad} />
        <span className="meta-item">{ticket.categoria || "Por clasificar"}</span>
        <span className="meta-item">
          <LocationLabel location={ticket.ubicacion} />
        </span>
      </div>
      {showGuidance &&
        (ticket.orientacion_sugerida || suggestedSteps.length > 0) && (
          <div className="analysis-box">
            <h4>Orientación sugerida</h4>
            <p>
              {canRespond
                ? "Prueba estos pasos y cuéntanos si resolvieron el problema."
                : "El caso sigue escalado a soporte manual; estas indicaciones no confirman que el problema esté resuelto."}
            </p>
            {ticket.orientacion_sugerida && (
              <p>{ticket.orientacion_sugerida}</p>
            )}
            {suggestedSteps.length > 0 && (
              <div>
                <h4>Pasos que puedes probar</h4>
                <ul>
                  {suggestedSteps.map((step, index) => (
                    <li key={`${ticket.ticket_id}-suggestion-${index}`}>
                      {step}
                    </li>
                  ))}
                </ul>
              </div>
            )}
            {ticket.fuentes_locales?.length > 0 && (
              <div>
                <h4>Guías locales consultadas</h4>
                <ul>
                  {ticket.fuentes_locales.map((source) => (
                    <li key={source.id}>{source.titulo}</li>
                  ))}
                </ul>
              </div>
            )}
            <WebSources
              sources={ticket.fuentes_web}
              searchEntryPoint={ticket.search_entry_point}
            />
          </div>
        )}
      {canRespond && (
        <div className="ticket-feedback">
          <p>¿La orientación resolvió el problema?</p>
          <div className="ticket-actions">
            <button
              className="button button-primary button-small"
              type="button"
              disabled={busy}
              onClick={() => onFeedback(ticket.ticket_id, true)}
            >
              {busy ? "Guardando…" : "Sí, se resolvió"}
            </button>
            <button
              className="button button-secondary button-small"
              type="button"
              disabled={busy}
              onClick={() => onFeedback(ticket.ticket_id, false)}
            >
              No, sigue igual
            </button>
          </div>
          <small>
            Si sigue igual, el ticket se enviará al tutor para revisión.
          </small>
        </div>
      )}
      <TicketEvents ticketId={ticket.ticket_id} csrfToken={csrfToken} />
    </article>
  );
}

export default function StudentDashboard({ user, csrfToken, showToast }) {
  const [tickets, setTickets] = useState([]);
  const [loading, setLoading] = useState(true);
  const [loadError, setLoadError] = useState("");
  const [formError, setFormError] = useState("");
  const [submitting, setSubmitting] = useState(false);
  const [busyTicket, setBusyTicket] = useState(null);

  const refreshTickets = useCallback(async () => {
    setLoading(true);
    setLoadError("");
    try {
      setTickets(await api("/tickets/mine", {}, csrfToken));
    } catch (error) {
      setLoadError(error.message);
    } finally {
      setLoading(false);
    }
  }, [csrfToken]);

  useEffect(() => {
    refreshTickets();
  }, [refreshTickets]);

  async function createTicket(event) {
    event.preventDefault();
    const form = event.currentTarget;
    const data = new FormData(form);
    setSubmitting(true);
    setFormError("");
    const request = {
      solicitante_id: user.actorId,
      rol_solicitante: "estudiante",
      ubicacion: {
        edificio: data.get("edificio") || null,
        salon: data.get("salon") || null,
        codigo_pc: data.get("codigo_pc") || null,
      },
      asunto: data.get("asunto"),
      descripcion: data.get("descripcion"),
    };
    try {
      const ticket = await api(
        "/tickets",
        { method: "POST", body: JSON.stringify(request) },
        csrfToken,
      );
      form.reset();
      showToast(
        ticket.estado === "ESCALADO"
          ? `Ticket ${ticket.ticket_id} guardado y escalado. Revisa el error del proceso.`
          : `Ticket ${ticket.ticket_id} creado correctamente.`,
        ticket.estado === "ESCALADO",
      );
      await refreshTickets();
    } catch (error) {
      setFormError(error.message);
    } finally {
      setSubmitting(false);
    }
  }

  async function submitFeedback(ticketId, solved) {
    setBusyTicket(ticketId);
    try {
      const ticket = await api(
        `/tickets/${encodeURIComponent(ticketId)}/feedback`,
        {
          method: "POST",
          body: JSON.stringify({ solucionado: solved }),
        },
        csrfToken,
      );
      setTickets((current) =>
        current.map((item) =>
          item.ticket_id === ticket.ticket_id ? ticket : item,
        ),
      );
      showToast(
        solved
          ? "Ticket marcado como resuelto."
          : "Ticket enviado al tutor para revisión.",
      );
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
          <span className="page-kicker">CENTRO DE SOPORTE · LABORATORIOS</span>
          <h1>¿En qué podemos ayudarte?</h1>
          <p>
            Describe el problema y dinos dónde ocurre. El equipo de soporte
            revisará tu solicitud y te mantendrá al tanto.
          </p>
        </div>
      </div>
      <div className="summary-grid">
        <article className="summary-card">
          <span className="summary-icon">＋</span>
          <div>
            <strong>1</strong>
            <span>Describe tu problema</span>
          </div>
        </article>
        <article className="summary-card">
          <span className="summary-icon blue">⌕</span>
          <div>
            <strong>2</strong>
            <span>El sistema investiga</span>
          </div>
        </article>
        <article className="summary-card">
          <span className="summary-icon amber">✓</span>
          <div>
            <strong>3</strong>
            <span>Soporte da seguimiento</span>
          </div>
        </article>
      </div>
      <div className="content-grid">
        <section className="panel">
          <div className="panel-heading">
            <div>
              <h2>Registrar un ticket</h2>
              <p>
                Incluye el salón y código de PC si el problema es en el
                laboratorio.
              </p>
            </div>
            <span className="panel-count">01</span>
          </div>
          <form className="ticket-form" onSubmit={createTicket}>
            <div className="form-field">
              <label htmlFor="ticketSubject">Asunto</label>
              <input
                id="ticketSubject"
                name="asunto"
                maxLength={160}
                placeholder="Ej. La PC no enciende"
                required
                minLength={4}
              />
            </div>
            <div className="form-field">
              <label htmlFor="ticketDescription">¿Qué está ocurriendo?</label>
              <textarea
                id="ticketDescription"
                name="descripcion"
                maxLength={4000}
                placeholder="Describe qué intentabas hacer y qué observaste."
                required
                minLength={10}
              />
            </div>
            <div className="form-row">
              <div className="form-field">
                <label htmlFor="building">Pabellón / edificio</label>
                <input
                  id="building"
                  name="edificio"
                  maxLength={100}
                  placeholder="Ej. Pabellón B"
                />
              </div>
              <div className="form-field">
                <label htmlFor="room">Salón / laboratorio</label>
                <input
                  id="room"
                  name="salon"
                  maxLength={100}
                  placeholder="Ej. B-204"
                />
              </div>
            </div>
            <div className="form-field">
              <label htmlFor="pcCode">Código de PC (si aplica)</label>
              <input
                id="pcCode"
                name="codigo_pc"
                maxLength={40}
                placeholder="Ej. PC-08"
              />
            </div>
            {formError && (
              <p className="form-error" role="alert">
                {formError}
              </p>
            )}
            <button
              className="button button-primary"
              type="submit"
              disabled={submitting}
            >
              {submitting ? "Analizando solicitud…" : "Enviar ticket"}{" "}
              <span aria-hidden="true">→</span>
            </button>
          </form>
        </section>
        <section>
          <div className="panel-heading">
            <div>
              <h2 className="section-title">Mis solicitudes</h2>
              <p>Consulta aquí el estado y la respuesta de soporte.</p>
            </div>
            <span className="panel-count">{tickets.length}</span>
          </div>
          <div className="ticket-list">
            {loading ? (
              <LoadingIndicator>Cargando tickets…</LoadingIndicator>
            ) : loadError ? (
              <EmptyState
                title="No se pudieron cargar tus tickets"
                message={loadError}
              />
            ) : tickets.length ? (
              tickets.map((ticket) => (
                <StudentTicketCard
                  key={ticket.ticket_id}
                  ticket={ticket}
                  csrfToken={csrfToken}
                  onFeedback={submitFeedback}
                  busy={busyTicket === ticket.ticket_id}
                />
              ))
            ) : (
              <EmptyState
                title="Aún no tienes tickets"
                message="Cuando envíes una solicitud, aparecerá aquí."
              />
            )}
          </div>
        </section>
      </div>
    </>
  );
}
