import { useState } from "react";
import logo from "../assets/urp-logo.jpg";
import { roleSettings } from "./api.js";

export function LoadingScreen() {
  return (
    <div className="session-loading" role="status" aria-live="polite">
      <span className="session-loading-spinner" aria-hidden="true" />
      <span>Verificando tu sesión…</span>
    </div>
  );
}

export function LoginView({
  demoEnabled,
  initialError = "",
  onLogin,
  onDemoLogin,
}) {
  const [loginError, setLoginError] = useState(initialError);
  const [demoError, setDemoError] = useState("");
  const [busy, setBusy] = useState(false);

  async function submitLogin(event) {
    event.preventDefault();
    setLoginError("");
    setBusy(true);
    const data = new FormData(event.currentTarget);
    try {
      await onLogin({
        username: data.get("username").trim(),
        password: data.get("password"),
      });
    } catch (error) {
      setLoginError(error.message);
    } finally {
      setBusy(false);
    }
  }

  async function submitDemoLogin(event) {
    event.preventDefault();
    setDemoError("");
    setBusy(true);
    const data = new FormData(event.currentTarget);
    try {
      await onDemoLogin({
        role: data.get("role"),
        token: data.get("token").trim(),
      });
    } catch (error) {
      setDemoError(error.message);
    } finally {
      setBusy(false);
    }
  }

  return (
    <main className="login-page">
      <div className="login-decoration decoration-one" />
      <div className="login-decoration decoration-two" />
      <section className="login-card">
        <div className="login-brand">
          <img src={logo} alt="Universidad Ricardo Palma" />
          <span>UNIVERSIDAD RICARDO PALMA</span>
        </div>
        <p className="eyebrow">SOPORTE DE LABORATORIOS</p>
        <h1>
          Tu espacio de
          <br />
          <span>soporte técnico</span>
        </h1>
        <p className="login-copy">
          Reporta incidentes, consulta su avance y coordina la atención en los
          laboratorios de ingeniería.
        </p>
        <form className="form-stack" onSubmit={submitLogin}>
          <label htmlFor="username">Usuario</label>
          <input
            id="username"
            name="username"
            autoComplete="username"
            placeholder="Tu usuario"
            required
            minLength={3}
          />
          <label htmlFor="password">Contraseña</label>
          <input
            id="password"
            name="password"
            type="password"
            autoComplete="current-password"
            placeholder="Tu contraseña"
            required
          />
          {loginError && (
            <p className="form-error" role="alert">
              {loginError}
            </p>
          )}
          <button
            className="button button-primary button-wide"
            type="submit"
            disabled={busy}
          >
            Ingresar al sistema <span aria-hidden="true">→</span>
          </button>
        </form>
        {demoEnabled && (
          <details className="demo-login">
            <summary>Acceso con token local de demostración</summary>
            <form className="form-stack" onSubmit={submitDemoLogin}>
              <label htmlFor="roleSelect">Ingresa como</label>
              <select id="roleSelect" name="role" defaultValue="student">
                <option value="student">Alumno / docente</option>
                <option value="tutor">Tutor de laboratorio</option>
                <option value="intern">Practicante</option>
              </select>
              <label htmlFor="accessToken">Token de acceso</label>
              <input
                id="accessToken"
                name="token"
                type="password"
                autoComplete="current-password"
                placeholder="Escribe tu token"
                required
              />
              <p className="field-hint">
                Solo disponible con la configuración de desarrollo local.
              </p>
              {demoError && (
                <p className="form-error" role="alert">
                  {demoError}
                </p>
              )}
              <button
                className="button button-secondary button-wide"
                type="submit"
                disabled={busy}
              >
                Ingresar con token
              </button>
            </form>
          </details>
        )}
      </section>
      <aside className="login-art" aria-label="Soporte universitario">
        <div className="art-orbit orbit-one" />
        <div className="art-orbit orbit-two" />
        <div className="art-content">
          <span className="art-kicker">TECNOLOGÍA QUE TE ACOMPAÑA</span>
          <h2>
            Una solución clara
            <br />
            para seguir aprendiendo.
          </h2>
          <p>
            El equipo de soporte coordina contigo, con el tutor y con los
            practicantes para atender cada incidente.
          </p>
          <div className="art-campus">
            <div className="campus-building">
              <span className="building-mark">URP</span>
              <div className="building-windows" />
            </div>
            <div className="campus-ground" />
          </div>
          <div className="art-caption">
            <span className="caption-dot" />
            Atención para laboratorios de ingeniería
          </div>
        </div>
      </aside>
    </main>
  );
}

export function PriorityBadge({ priority }) {
  const classes = {
    CRITICA: "badge-critical",
    ALTA: "badge-high",
    BAJA: "badge-low",
  };
  return (
    <span className={`badge ${classes[priority] || ""}`}>
      {priority || "SIN PRIORIDAD"}
    </span>
  );
}

export function StatusBadge({ status }) {
  const pending = [
    "PENDIENTE_APROBACION_TUTOR",
    "PENDIENTE_PRACTICANTE",
    "EN_ATENCION",
    "INVESTIGANDO",
    "ESPERANDO_USUARIO",
  ];
  const className =
    status === "RESUELTO"
      ? "badge-resolved"
      : pending.includes(status)
        ? "badge-pending"
        : "";
  return (
    <span className={`badge ${className}`}>
      {String(status || "").replaceAll("_", " ")}
    </span>
  );
}

export function LocationLabel({ location = {} }) {
  const label = [location.edificio, location.salon, location.codigo_pc]
    .filter(Boolean)
    .join(" · ");
  return <>{label || "Ubicación no especificada"}</>;
}

export function EmptyState({ title, message }) {
  return (
    <div className="empty-state">
      <div>
        <strong>{title}</strong>
        {message}
      </div>
    </div>
  );
}

function NotificationPanel({
  notifications,
  unreadCount,
  onMarkRead,
  onClose,
}) {
  return (
    <section
      className="notification-panel"
      aria-label="Notificaciones"
      id="notificationPanel"
    >
      <div className="notification-heading">
        <strong>Notificaciones</strong>
        <span>{unreadCount ? `${unreadCount} sin leer` : "Todo al día"}</span>
        <button
          type="button"
          className="notification-close"
          onClick={onClose}
          aria-label="Cerrar notificaciones"
        >
          ×
        </button>
      </div>
      <div className="notification-list">
        {notifications.length ? (
          notifications.map((item) => (
            <button
              key={item.id}
              className={`notification-item${item.leido_en ? "" : " unread"}`}
              type="button"
              onClick={() => !item.leido_en && onMarkRead(item.id)}
            >
              <strong>{item.title}</strong>
              <span>{item.message}</span>
              <small>
                {new Date(item.creado_en).toLocaleString("es-PE")}
                {!item.leido_en && " · Marcar como leída"}
              </small>
            </button>
          ))
        ) : (
          <EmptyState
            title="Sin notificaciones"
            message="Los cambios de tus tickets aparecerán aquí."
          />
        )}
      </div>
    </section>
  );
}

export function AppShell({
  user,
  activeView,
  onNavigate,
  onLogout,
  notifications,
  unreadCount,
  notificationOpen,
  onToggleNotifications,
  onMarkRead,
  children,
}) {
  const settings = roleSettings[user.role];
  const displayName = user.nombre || settings.name;
  return (
    <div className="app-layout">
      <aside className="sidebar">
        <a className="sidebar-brand" href="#" aria-label="Inicio">
          <img src={logo} alt="" />
          <span>
            <strong>URP</strong>
            <small>Mesa de ayuda</small>
          </span>
        </a>
        <div className="sidebar-label">ESPACIO DE TRABAJO</div>
        <nav className="side-navigation">
          {settings.navigation.map((item) => (
            <button
              key={item.id}
              className={`nav-button${activeView === item.id ? " active" : ""}`}
              type="button"
              data-view={item.id}
              aria-current={activeView === item.id ? "page" : undefined}
              onClick={() => onNavigate(item.id)}
            >
              <span className="nav-icon" aria-hidden="true">
                {item.icon}
              </span>
              {item.label}
            </button>
          ))}
        </nav>
        <div className="sidebar-bottom">
          <div className="support-note">
            <span className="support-icon" aria-hidden="true">
              ?
            </span>
            <div>
              <strong>¿Necesitas ayuda?</strong>
              <span>Registra un ticket para comenzar.</span>
            </div>
          </div>
          <button className="logout-button" type="button" onClick={onLogout}>
            <span aria-hidden="true">↪</span> Cerrar sesión
          </button>
        </div>
      </aside>
      <main className="workspace">
        <header className="topbar">
          <div className="breadcrumb">
            <span>URP</span>
            <span className="breadcrumb-separator">/</span>
            <strong>{settings.navigation.find((item) => item.id === activeView)?.label || "Panel"}</strong>
          </div>
          <div className="topbar-user">
            <span className="online-indicator" />
            <span className="role-name">{displayName}</span>
            <span className="user-avatar">
              {displayName.slice(0, 1).toUpperCase()}
            </span>
            <div className="notification-wrapper">
              <button
                className="notification-button"
                type="button"
                aria-expanded={notificationOpen}
                aria-controls="notificationPanel"
                aria-label="Notificaciones"
                onClick={onToggleNotifications}
              >
                <span aria-hidden="true">♢</span>
                {unreadCount > 0 && (
                  <span className="notification-count">
                    {Math.min(unreadCount, 99)}
                  </span>
                )}
              </button>
              {notificationOpen && (
                <NotificationPanel
                  notifications={notifications}
                  unreadCount={unreadCount}
                  onMarkRead={onMarkRead}
                  onClose={onToggleNotifications}
                />
              )}
            </div>
          </div>
        </header>
        <section className="screen-content" aria-live="polite">
          {children}
        </section>
      </main>
    </div>
  );
}

export function Toast({ message, isError }) {
  if (!message) return null;
  return (
    <div
      className={`toast visible${isError ? " error" : ""}`}
      role="status"
      aria-live="polite"
    >
      {message}
    </div>
  );
}

export function LoadingIndicator({ children }) {
  return <span className="loading">{children}</span>;
}
