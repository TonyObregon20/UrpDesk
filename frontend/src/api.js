export async function api(path, options = {}, csrfToken = null) {
  const method = (options.method || "GET").toUpperCase();
  const response = await fetch(path, {
    ...options,
    credentials: "same-origin",
    headers: {
      ...(options.body ? { "Content-Type": "application/json" } : {}),
      ...(csrfToken && !["GET", "HEAD", "OPTIONS"].includes(method)
        ? { "X-CSRF-Token": csrfToken }
        : {}),
      ...options.headers,
    },
  });
  const rawBody = await response.text();
  let body;
  try {
    body = rawBody ? JSON.parse(rawBody) : null;
  } catch {
    body = rawBody;
  }
  if (!response.ok) {
    const detail =
      typeof body === "object" && body !== null
        ? body.detail || body.error || response.statusText
        : body || response.statusText;
    const error = new Error(
      typeof detail === "string" ? detail : JSON.stringify(detail),
    );
    error.status = response.status;
    throw error;
  }
  return body;
}

export const roleSettings = {
  student: {
    name: "Alumno / docente",
    navigation: [{ id: "home", label: "Mis tickets", icon: "▤" }],
  },
  tutor: {
    name: "Tutor de laboratorio",
    navigation: [
      { id: "home", label: "Revisiones pendientes", icon: "✓" },
      { id: "users", label: "Administrar usuarios", icon: "＋" },
      { id: "reports", label: "Reportes", icon: "▤" },
    ],
  },
  intern: {
    name: "Practicante",
    navigation: [{ id: "home", label: "Mis tareas", icon: "▣" }],
  },
};

export function formatDate(value) {
  return new Date(value).toLocaleString("es-PE", {
    timeZone: "America/Lima",
  });
}
