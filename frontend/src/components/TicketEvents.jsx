import { useState } from "react";
import { api, formatDate } from "../api.js";

export default function TicketEvents({ ticketId, csrfToken }) {
  const [open, setOpen] = useState(false);
  const [events, setEvents] = useState([]);
  const [loading, setLoading] = useState(false);
  const [error, setError] = useState("");

  async function toggleEvents() {
    if (open) {
      setOpen(false);
      return;
    }
    setOpen(true);
    setLoading(true);
    setError("");
    try {
      setEvents(
        await api(
          `/tickets/${encodeURIComponent(ticketId)}/events`,
          {},
          csrfToken,
        ),
      );
    } catch (requestError) {
      setError(requestError.message);
    } finally {
      setLoading(false);
    }
  }

  return (
    <>
      <div className="ticket-actions">
        <button
          className="button button-secondary button-small"
          type="button"
          onClick={toggleEvents}
        >
          {open ? "Ocultar seguimiento" : "Ver seguimiento"}
        </button>
      </div>
      {open && (
        <div className="ticket-events">
          <div className="analysis-box">
            <h4>Historial de seguimiento</h4>
            {loading ? (
              <p>Cargando historial…</p>
            ) : error ? (
              <p>{error}</p>
            ) : events.length ? (
              <ul>
                {events.map((item, index) => (
                  <li key={`${item.creado_en}-${index}`}>
                    {item.tipo.replaceAll("_", " ")} ·{" "}
                    {formatDate(item.creado_en)}
                  </li>
                ))}
              </ul>
            ) : (
              <p>Sin eventos registrados.</p>
            )}
          </div>
        </div>
      )}
    </>
  );
}
