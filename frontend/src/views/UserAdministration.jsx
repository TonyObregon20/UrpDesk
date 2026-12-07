import { useCallback, useEffect, useRef, useState } from "react";
import { api } from "../api.js";
import { EmptyState, LoadingIndicator } from "../components.jsx";

function userRoleLabel(role) {
  return (
    {
      student: "Alumno / docente",
      tutor: "Tutor",
      intern: "Practicante",
    }[role] || role
  );
}

export default function UserAdministration({
  user,
  csrfToken,
  showToast,
  onLogout,
}) {
  const [users, setUsers] = useState([]);
  const [loading, setLoading] = useState(true);
  const [loadError, setLoadError] = useState("");
  const [formError, setFormError] = useState("");
  const [creating, setCreating] = useState(false);
  const [passwordUser, setPasswordUser] = useState(null);
  const [passwordError, setPasswordError] = useState("");
  const [savingPassword, setSavingPassword] = useState(false);
  const dialogRef = useRef(null);

  const refreshUsers = useCallback(async () => {
    setLoading(true);
    setLoadError("");
    try {
      setUsers(await api("/users", {}, csrfToken));
    } catch (error) {
      setLoadError(error.message);
    } finally {
      setLoading(false);
    }
  }, [csrfToken]);

  useEffect(() => {
    refreshUsers();
  }, [refreshUsers]);

  useEffect(() => {
    const dialog = dialogRef.current;
    if (!dialog) return;
    if (passwordUser && !dialog.open) dialog.showModal();
    if (!passwordUser && dialog.open) dialog.close();
  }, [passwordUser]);

  async function createUser(event) {
    event.preventDefault();
    const form = event.currentTarget;
    setCreating(true);
    setFormError("");
    try {
      const newUser = await api(
        "/users",
        {
          method: "POST",
          body: JSON.stringify(Object.fromEntries(new FormData(form))),
        },
        csrfToken,
      );
      form.reset();
      showToast(`Cuenta creada para ${newUser.nombre}.`);
      await refreshUsers();
    } catch (error) {
      setFormError(error.message);
    } finally {
      setCreating(false);
    }
  }

  async function updateStatus(targetUser, activate) {
    const action = activate ? "reactivar" : "desactivar";
    if (!window.confirm(`¿Deseas ${action} la cuenta de ${targetUser.nombre}?`)) {
      return;
    }
    try {
      await api(
        `/users/${encodeURIComponent(targetUser.id)}/status`,
        {
          method: "PATCH",
          body: JSON.stringify({ activo: activate }),
        },
        csrfToken,
      );
      showToast(
        activate
          ? "Cuenta reactivada."
          : "Cuenta desactivada; sus sesiones fueron revocadas.",
      );
      await refreshUsers();
    } catch (error) {
      showToast(error.message, true);
    }
  }

  async function resetPassword(event) {
    event.preventDefault();
    const form = event.currentTarget;
    const password = new FormData(form).get("password");
    setPasswordError("");
    setSavingPassword(true);
    try {
      await api(
        `/users/${encodeURIComponent(passwordUser.id)}/reset-password`,
        { method: "POST", body: JSON.stringify({ password }) },
        csrfToken,
      );
      const target = passwordUser;
      setPasswordUser(null);
      form.reset();
      if (target.id === user.actorId) {
        onLogout(
          false,
          "Tu contraseña cambió. Inicia sesión con la nueva contraseña.",
        );
        return;
      }
      showToast("Contraseña restablecida; se cerraron las sesiones de esa cuenta.");
    } catch (error) {
      setPasswordError(error.message);
    } finally {
      setSavingPassword(false);
    }
  }

  return (
    <>
      <div className="page-heading">
        <div>
          <span className="page-kicker">GESTIÓN DE ACCESOS</span>
          <h1>Usuarios y practicantes</h1>
          <p>
            Crea cuentas con credenciales propias. Solo los tutores pueden
            administrar usuarios.
          </p>
        </div>
      </div>
      <div className="content-grid user-management">
        <section className="panel">
          <div className="panel-heading">
            <div>
              <h2>Crear cuenta</h2>
              <p>Elige el rol y comparte las credenciales de forma segura.</p>
            </div>
          </div>
          <form className="ticket-form" onSubmit={createUser}>
            <div className="form-field">
              <label htmlFor="newUserName">Nombre completo</label>
              <input
                id="newUserName"
                name="nombre"
                maxLength={100}
                required
                minLength={2}
              />
            </div>
            <div className="form-field">
              <label htmlFor="newUsername">Nombre de usuario</label>
              <input
                id="newUsername"
                name="username"
                maxLength={40}
                pattern="[A-Za-z0-9._-]+"
                required
                minLength={3}
                autoComplete="off"
              />
            </div>
            <div className="form-field">
              <label htmlFor="newUserRole">Rol</label>
              <select id="newUserRole" name="role" defaultValue="student">
                <option value="student">Alumno / docente</option>
                <option value="intern">Practicante</option>
                <option value="tutor">Tutor</option>
              </select>
            </div>
            <div className="form-field">
              <label htmlFor="newUserPassword">Contraseña inicial</label>
              <input
                id="newUserPassword"
                name="password"
                type="password"
                minLength={10}
                maxLength={128}
                required
                autoComplete="new-password"
              />
              <span className="field-hint">Mínimo 10 caracteres.</span>
            </div>
            {formError && (
              <p className="form-error" role="alert">
                {formError}
              </p>
            )}
            <button
              className="button button-primary"
              type="submit"
              disabled={creating}
            >
              {creating ? "Creando cuenta…" : "Crear cuenta"}
            </button>
          </form>
        </section>
        <section>
          <div className="panel-heading">
            <div>
              <h2 className="section-title">Cuentas registradas</h2>
              <p>
                Los practicantes creados aquí estarán disponibles para asignar
                tickets.
              </p>
            </div>
            <span className="panel-count">{users.length}</span>
          </div>
          <div className="user-list">
            {loading ? (
              <LoadingIndicator>Cargando cuentas…</LoadingIndicator>
            ) : loadError ? (
              <EmptyState
                title="No se pudieron cargar las cuentas"
                message={loadError}
              />
            ) : users.length ? (
              users.map((account) => (
                <article className="user-card" key={account.id}>
                  <div>
                    <strong>{account.nombre}</strong>
                    <span>
                      {account.username} · {account.id}
                    </span>
                  </div>
                  <div className="user-card-actions">
                    <span
                      className={`badge${account.activo ? "" : " badge-inactive"}`}
                    >
                      {userRoleLabel(account.role)} ·{" "}
                      {account.activo ? "Activo" : "Inactivo"}
                    </span>
                    <button
                      className="button button-secondary button-small"
                      type="button"
                      onClick={() => {
                        setPasswordUser(account);
                        setPasswordError("");
                      }}
                    >
                      Restablecer contraseña
                    </button>
                    <button
                      className={`button ${account.activo ? "button-danger" : "button-secondary"} button-small`}
                      type="button"
                      disabled={account.id === user.actorId && account.activo}
                      onClick={() => updateStatus(account, !account.activo)}
                    >
                      {account.activo ? "Desactivar" : "Reactivar"}
                    </button>
                  </div>
                </article>
              ))
            ) : (
              <EmptyState
                title="Aún no hay cuentas"
                message="Crea la primera cuenta desde el formulario."
              />
            )}
          </div>
        </section>
      </div>
      <dialog
        className="password-dialog"
        ref={dialogRef}
        onCancel={(event) => {
          event.preventDefault();
          setPasswordUser(null);
        }}
      >
        <form className="ticket-form" onSubmit={resetPassword}>
          <h2>Restablecer contraseña</h2>
          <p>
            La contraseña nueva revocará las sesiones actuales de esta cuenta.
          </p>
          <div className="form-field">
            <label htmlFor="passwordResetValue">Nueva contraseña</label>
            <input
              id="passwordResetValue"
              name="password"
              type="password"
              minLength={10}
              maxLength={128}
              required
              autoComplete="new-password"
            />
          </div>
          {passwordError && (
            <p className="form-error" role="alert">
              {passwordError}
            </p>
          )}
          <div className="dialog-actions">
            <button
              className="button button-secondary"
              type="button"
              disabled={savingPassword}
              onClick={() => setPasswordUser(null)}
            >
              Cancelar
            </button>
            <button
              className="button button-primary"
              type="submit"
              disabled={savingPassword}
            >
              {savingPassword ? "Guardando…" : "Guardar contraseña"}
            </button>
          </div>
        </form>
      </dialog>
    </>
  );
}
