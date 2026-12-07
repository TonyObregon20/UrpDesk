import { useCallback, useEffect, useRef, useState } from "react";
import { api, roleSettings } from "./api.js";
import {
  AppShell,
  LoadingScreen,
  LoginView,
  Toast,
} from "./components.jsx";
import InternDashboard from "./views/InternDashboard.jsx";
import StudentDashboard from "./views/StudentDashboard.jsx";
import TicketReports from "./views/TicketReports.jsx";
import TutorDashboard from "./views/TutorDashboard.jsx";
import UserAdministration from "./views/UserAdministration.jsx";

function makeUser(result) {
  return {
    role: result.role,
    actorId: result.actor_id,
    nombre: result.nombre,
    csrfToken: result.csrf_token,
  };
}

export default function App() {
  const [phase, setPhase] = useState("restoring");
  const [user, setUser] = useState(null);
  const [demoEnabled, setDemoEnabled] = useState(false);
  const [activeView, setActiveView] = useState("home");
  const [loginMessage, setLoginMessage] = useState("");
  const [notifications, setNotifications] = useState([]);
  const [unreadCount, setUnreadCount] = useState(0);
  const [notificationOpen, setNotificationOpen] = useState(false);
  const [toast, setToast] = useState(null);
  const toastTimer = useRef(null);
  const notificationState = useRef({ unreadCount: 0, loaded: false });

  const showToast = useCallback((message, isError = false) => {
    window.clearTimeout(toastTimer.current);
    setToast({ message, isError });
    toastTimer.current = window.setTimeout(() => setToast(null), 4000);
  }, []);

  const request = useCallback(
    (path, options = {}) => api(path, options, user?.csrfToken),
    [user?.csrfToken],
  );

  const logout = useCallback(
    (revokeSession = true, message = "") => {
      if (revokeSession && user) {
        request("/auth/logout", { method: "POST" }).catch((error) =>
          showToast(
            `No se pudo cerrar la sesión en el servidor: ${error.message}`,
            true,
          ),
        );
      }
      setUser(null);
      setActiveView("home");
      setNotifications([]);
      setUnreadCount(0);
      setNotificationOpen(false);
      notificationState.current = { unreadCount: 0, loaded: false };
      setLoginMessage(message);
    },
    [request, showToast, user],
  );

  useEffect(() => {
    let active = true;
    api("/auth/config")
      .then((config) => {
        if (active) setDemoEnabled(config.demo_login_enabled);
      })
      .catch((error) => {
        console.error("No se pudo cargar la configuración de acceso.", error);
      });

    api("/auth/session")
      .then((session) => {
        if (active && session.authenticated) setUser(makeUser(session));
      })
      .catch((error) => {
        console.error("No se pudo restaurar la sesión.", error);
      })
      .finally(() => {
        if (active) setPhase("ready");
      });

    return () => {
      active = false;
      window.clearTimeout(toastTimer.current);
    };
  }, []);

  const authenticate = useCallback(async (path, credentials) => {
    const result = await api(path, {
      method: "POST",
      body: JSON.stringify(credentials),
    });
    setLoginMessage("");
    setActiveView("home");
    setUser(makeUser(result));
  }, []);

  const refreshNotifications = useCallback(
    async (initial = false) => {
      try {
        const result = await request("/notifications");
        const previousCount = notificationState.current.unreadCount;
        if (
          !initial &&
          notificationState.current.loaded &&
          result.unread_count > previousCount
        ) {
          showToast("Tienes una nueva notificación.");
        }
        notificationState.current = {
          unreadCount: result.unread_count,
          loaded: true,
        };
        setUnreadCount(result.unread_count);
        setNotifications(result.items);
      } catch (error) {
        if (error.status === 401) {
          logout(
            false,
            "Tu sesión venció o la cuenta fue desactivada. Vuelve a ingresar.",
          );
        } else {
          showToast(error.message, true);
        }
      }
    },
    [logout, request, showToast],
  );

  useEffect(() => {
    if (!user) return undefined;
    refreshNotifications(true);
    const timer = window.setInterval(() => refreshNotifications(), 30000);
    return () => window.clearInterval(timer);
  }, [refreshNotifications, user]);

  useEffect(
    () => () => window.clearTimeout(toastTimer.current),
    [],
  );

  async function markNotificationRead(notificationId) {
    try {
      await request(`/notifications/${notificationId}/read`, {
        method: "POST",
      });
      await refreshNotifications(true);
    } catch (error) {
      showToast(error.message, true);
    }
  }

  function renderActiveView() {
    if (user.role === "student") {
      return (
        <StudentDashboard
          user={user}
          csrfToken={user.csrfToken}
          showToast={showToast}
        />
      );
    }
    if (user.role === "intern") {
      return (
        <InternDashboard
          csrfToken={user.csrfToken}
          showToast={showToast}
        />
      );
    }
    if (activeView === "users") {
      return (
        <UserAdministration
          user={user}
          csrfToken={user.csrfToken}
          showToast={showToast}
          onLogout={logout}
        />
      );
    }
    if (activeView === "reports") {
      return <TicketReports csrfToken={user.csrfToken} />;
    }
    return (
      <TutorDashboard
        csrfToken={user.csrfToken}
        showToast={showToast}
        onGenerateReport={() => setActiveView("reports")}
      />
    );
  }

  if (phase === "restoring") return <LoadingScreen />;

  return (
    <>
      {user ? (
        <AppShell
          user={user}
          activeView={activeView}
          onNavigate={setActiveView}
          onLogout={() => logout()}
          notifications={notifications}
          unreadCount={unreadCount}
          notificationOpen={notificationOpen}
          onToggleNotifications={() =>
            setNotificationOpen((open) => !open)
          }
          onMarkRead={markNotificationRead}
        >
          {roleSettings[user.role] ? renderActiveView() : null}
        </AppShell>
      ) : (
        <LoginView
          demoEnabled={demoEnabled}
          initialError={loginMessage}
          onLogin={(credentials) => authenticate("/auth/login", credentials)}
          onDemoLogin={(credentials) =>
            authenticate("/auth/demo-login", credentials)
          }
        />
      )}
      <Toast message={toast?.message} isError={toast?.isError} />
    </>
  );
}
