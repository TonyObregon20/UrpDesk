import { useCallback, useEffect, useState } from "react";
import { api, formatDate } from "../api.js";
import {
  EmptyState,
  LoadingIndicator,
  LocationLabel,
  PriorityBadge,
  StatusBadge,
} from "../components.jsx";

function InternTaskCard({ ticket, csrfToken, onRefresh, showToast }) {
  const [note, setNote] = useState("");
  const [busy, setBusy] = useState(false);
  const pending = ticket.estado === "PENDIENTE_PRACTICANTE";

  async function startTask() {
    setBusy(true);
    try {
      await api(
        `/intern/tasks/${encodeURIComponent(ticket.ticket_id)}/start`,
        { method: "POST" },
        csrfToken,
      );
      showToast("Atención iniciada.");
      await onRefresh();
    } catch (error) {
      showToast(error.message, true);
    } finally {
      setBusy(false);
    }
  }

  async function completeTask(escalar) {
    if (note.trim().length < 3) {
      showToast("Agrega una nota breve sobre la atención.", true);
      return;
    }
    setBusy(true);
    try {
      await api(
        `/intern/tasks/${encodeURIComponent(ticket.ticket_id)}/complete`,
        {
          method: "POST",
          body: JSON.stringify({ nota: note.trim(), escalar }),
        },
        csrfToken,
      );
      showToast(
        escalar
          ? "Caso devuelto al tutor para revisión y resolución."
          : "Tarea marcada como resuelta.",
      );
      await onRefresh();
    } catch (error) {
      showToast(error.message, true);
    } finally {
      setBusy(false);
    }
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
      <div className="task-location">
        <span aria-hidden="true">⌖</span>
        <LocationLabel location={ticket.ubicacion} />
      </div>
      <div className="ticket-meta">
        <span className="meta-item">
          {ticket.categoria || "Soporte de laboratorio"}
        </span>
        <span className="meta-item">Asignado a ti</span>
      </div>
      <textarea
        className="task-note"
        maxLength={1500}
        minLength={3}
        placeholder="Registra qué revisaste y el resultado."
        value={note}
        onChange={(event) => setNote(event.target.value)}
        disabled={busy}
      />
      <div className="task-card-footer">
        {pending ? (
          <button
            className="button button-secondary button-small"
            type="button"
            onClick={startTask}
            disabled={busy}
          >
            Iniciar atención
          </button>
        ) : (
          <span className="loading">Atención en curso</span>
        )}
        <div className="ticket-actions">
          <button
            className="button button-danger button-small"
            type="button"
            onClick={() => completeTask(true)}
            disabled={busy}
          >
            Escalar
          </button>
          <button
            className="button button-primary button-small"
            type="button"
            onClick={() => completeTask(false)}
            disabled={busy}
          >
            Marcar resuelto
          </button>
        </div>
      </div>
    </article>
  );
}

function InternResolvedTaskCard({ ticket }) {
  return (
    <article className="ticket-card">
      <div className="ticket-topline">
        <span className="ticket-id">{ticket.ticket_id}</span>
        <StatusBadge status={ticket.estado} />
      </div>
      <h3>{ticket.asunto}</h3>
      <p>{ticket.descripcion}</p>
      <div className="ticket-meta">
        <span className="meta-item">
          <LocationLabel location={ticket.ubicacion} />
        </span>
        <span className="meta-item">
          Resuelta: {formatDate(ticket.fecha_resolucion)}
        </span>
      </div>
      <div className="analysis-box">
        <h4>Detalle de la atención</h4>
        <p>{ticket.nota_resolucion || ticket.respuesta}</p>
      </div>
    </article>
  );
}

export default function InternDashboard({ csrfToken, showToast }) {
  const [tasks, setTasks] = useState([]);
  const [resolvedTasks, setResolvedTasks] = useState([]);
  const [loading, setLoading] = useState(true);
  const [loadError, setLoadError] = useState("");

  const refresh = useCallback(async () => {
    setLoading(true);
    setLoadError("");
    try {
      const [activeTasks, completedTasks] = await Promise.all([
        api("/intern/tasks", {}, csrfToken),
        api("/intern/tasks/resolved", {}, csrfToken),
      ]);
      setTasks(activeTasks);
      setResolvedTasks(completedTasks);
    } catch (error) {
      setLoadError(error.message);
    } finally {
      setLoading(false);
    }
  }, [csrfToken]);

  useEffect(() => {
    refresh();
  }, [refresh]);

  return (
    <>
      <div className="page-heading">
        <div>
          <span className="page-kicker">PANEL DEL PRACTICANTE</span>
          <h1>Tu bandeja de atención</h1>
          <p>
            Revisa la ubicación y el contexto del incidente. Registra el
            resultado o escálalo si requiere apoyo técnico.
          </p>
        </div>
        <button className="button button-secondary" type="button" onClick={refresh}>
          Actualizar lista
        </button>
      </div>
      <div className="summary-grid">
        <article className="summary-card">
          <span className="summary-icon blue">▣</span>
          <div>
            <strong>{loading ? "—" : tasks.length}</strong>
            <span>Tareas activas asignadas</span>
          </div>
        </article>
        <article className="summary-card">
          <span className="summary-icon amber">⌖</span>
          <div>
            <strong>Laboratorio</strong>
            <span>Ubicación incluida en cada tarea</span>
          </div>
        </article>
        <article className="summary-card">
          <span className="summary-icon">✓</span>
          <div>
            <strong>Seguimiento</strong>
            <span>Registra el resultado de la visita</span>
          </div>
        </article>
      </div>
      <section>
        <h2 className="section-title">Tareas</h2>
        <div className="task-list">
          {loading ? (
            <LoadingIndicator>Cargando tareas…</LoadingIndicator>
          ) : loadError ? (
            <EmptyState
              title="No se pudieron cargar las tareas"
              message={loadError}
            />
          ) : tasks.length ? (
            tasks.map((ticket) => (
              <InternTaskCard
                key={ticket.ticket_id}
                ticket={ticket}
                csrfToken={csrfToken}
                onRefresh={refresh}
                showToast={showToast}
              />
            ))
          ) : (
            <EmptyState
              title="No tienes tareas pendientes"
              message="Cuando el tutor te asigne una visita, aparecerá aquí."
            />
          )}
        </div>
      </section>
      <section>
        <h2 className="section-title">Tareas resueltas</h2>
        <div className="task-list">
          {loading ? (
            <LoadingIndicator>Cargando historial…</LoadingIndicator>
          ) : loadError ? (
            <EmptyState
              title="No se pudo cargar el historial"
              message={loadError}
            />
          ) : resolvedTasks.length ? (
            resolvedTasks.map((ticket) => (
              <InternResolvedTaskCard key={ticket.ticket_id} ticket={ticket} />
            ))
          ) : (
            <EmptyState
              title="Aún no tienes tareas resueltas"
              message="Las tareas que marques como resueltas aparecerán aquí con el detalle registrado."
            />
          )}
        </div>
      </section>
    </>
  );
}
