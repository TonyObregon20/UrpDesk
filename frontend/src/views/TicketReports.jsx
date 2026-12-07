import { useState } from "react";

export default function TicketReports({ csrfToken }) {
  const [error, setError] = useState("");
  const [busy, setBusy] = useState(false);

  async function downloadReport(event) {
    event.preventDefault();
    const params = new URLSearchParams();
    for (const [key, value] of new FormData(event.currentTarget)) {
      if (value) params.set(key, value);
    }
    setError("");
    setBusy(true);
    try {
      const response = await fetch(`/reports/tickets.csv?${params}`, {
        credentials: "same-origin",
        headers: csrfToken ? { "X-CSRF-Token": csrfToken } : {},
      });
      if (!response.ok) {
        const body = await response.json();
        throw new Error(body.detail || response.statusText);
      }
      const url = URL.createObjectURL(await response.blob());
      const link = document.createElement("a");
      link.href = url;
      link.download = "tickets.csv";
      link.click();
      window.setTimeout(() => URL.revokeObjectURL(url), 1000);
    } catch (requestError) {
      setError(requestError.message);
    } finally {
      setBusy(false);
    }
  }

  return (
    <>
      <div className="page-heading">
        <div>
          <span className="page-kicker">SEGUIMIENTO Y MÉTRICAS</span>
          <h1>Reporte de tickets</h1>
          <p>
            Genera un CSV con docente, fechas, solución, origen de la guía y
            modalidad de resolución. Filtra por rango de fechas y otros criterios.
          </p>
        </div>
      </div>
      <section className="panel report-panel">
        <form className="ticket-form" onSubmit={downloadReport}>
          <div className="form-row">
            <div className="form-field">
              <label htmlFor="reportFrom">Desde</label>
              <input id="reportFrom" name="desde" type="date" />
            </div>
            <div className="form-field">
              <label htmlFor="reportUntil">Hasta</label>
              <input id="reportUntil" name="hasta" type="date" />
            </div>
          </div>
          <div className="form-row">
            <div className="form-field">
              <label htmlFor="reportStatus">Estado</label>
              <select id="reportStatus" name="estado" defaultValue="">
                <option value="">Todos los estados</option>
                <option value="INVESTIGANDO">Investigando</option>
                <option value="PENDIENTE_APROBACION_TUTOR">
                  Pendiente de tutor
                </option>
                <option value="PENDIENTE_PRACTICANTE">
                  Pendiente de practicante
                </option>
                <option value="EN_ATENCION">En atención</option>
                <option value="ESPERANDO_USUARIO">Esperando usuario</option>
                <option value="RESUELTO">Resuelto</option>
                <option value="ESCALADO">Escalado</option>
              </select>
            </div>
            <div className="form-field">
              <label htmlFor="reportOrigin">Origen de la orientación</label>
              <select id="reportOrigin" name="origen" defaultValue="">
                <option value="">Todos los orígenes</option>
                <option value="local">Base local</option>
                <option value="internet">Internet</option>
              </select>
            </div>
          </div>
          <div className="form-row">
            <div className="form-field">
              <label htmlFor="reportModality">Modalidad de resolución</label>
              <select id="reportModality" name="modalidad" defaultValue="">
                <option value="">Todas las modalidades</option>
                <option value="remoto">Remoto con instrucciones</option>
                <option value="practicante">Atención por practicante</option>
              </select>
            </div>
          </div>
          {error && (
            <p className="form-error" role="alert">
              {error}
            </p>
          )}
          <button
            className="button button-primary"
            type="submit"
            disabled={busy}
          >
            {busy ? "Preparando reporte…" : "Generar y descargar reporte"}
          </button>
        </form>
      </section>
    </>
  );
}
