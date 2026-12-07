import os
from dataclasses import dataclass
from pathlib import Path

from dotenv import load_dotenv


ROOT_DIR = Path(__file__).resolve().parents[2]
load_dotenv(ROOT_DIR / ".env")


@dataclass(frozen=True)
class Settings:
    gemini_api_key: str | None
    gemini_model: str
    database_url: str
    app_env: str
    session_ttl_hours: int
    agent_investigation_timeout_seconds: int
    initial_tutor_username: str | None
    initial_tutor_password: str | None
    initial_tutor_name: str
    tokens: dict[str, tuple[str, str]]


def get_settings() -> Settings:
    app_env = os.getenv("APP_ENV", "development").strip().lower()
    if app_env not in {"development", "test", "production"}:
        raise ValueError("APP_ENV debe ser development, test o production.")
    session_ttl_hours = int(os.getenv("SESSION_TTL_HOURS", "12"))
    if not 1 <= session_ttl_hours <= 168:
        raise ValueError("SESSION_TTL_HOURS debe estar entre 1 y 168.")
    agent_investigation_timeout_seconds = int(
        os.getenv("AGENT_INVESTIGATION_TIMEOUT_SECONDS", "60")
    )
    if not 1 <= agent_investigation_timeout_seconds <= 300:
        raise ValueError(
            "AGENT_INVESTIGATION_TIMEOUT_SECONDS debe estar entre 1 y 300."
        )
    tokens = {}
    if app_env in {"development", "test"}:
        tokens = {
            os.getenv("STUDENT_TOKEN", "student-demo-token"): ("student", "STU-DEMO"),
            os.getenv("TUTOR_TOKEN", "tutor-demo-token"): ("tutor", "TUT-104"),
            os.getenv("INTERN_018_TOKEN", "intern-018-demo-token"): (
                "intern",
                "PRAC-018",
            ),
            os.getenv("INTERN_019_TOKEN", "intern-019-demo-token"): (
                "intern",
                "PRAC-019",
            ),
        }
    return Settings(
        gemini_api_key=os.getenv("GEMINI_API_KEY"),
        gemini_model=os.getenv("GEMINI_MODEL", "gemini-3.8-flash"),
        database_url=os.getenv(
            "DATABASE_URL",
            os.getenv("DATABASE_PATH", str(ROOT_DIR / "support.db")),
        ),
        app_env=app_env,
        session_ttl_hours=session_ttl_hours,
        agent_investigation_timeout_seconds=agent_investigation_timeout_seconds,
        initial_tutor_username=os.getenv("INITIAL_TUTOR_USERNAME"),
        initial_tutor_password=os.getenv("INITIAL_TUTOR_PASSWORD"),
        initial_tutor_name=os.getenv("INITIAL_TUTOR_NAME", "Administrador"),
        tokens=tokens,
    )
