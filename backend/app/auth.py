import hashlib
import secrets
from dataclasses import dataclass
from datetime import datetime, timezone

from fastapi import Depends, HTTPException, Request
from fastapi.security import HTTPAuthorizationCredentials, HTTPBearer

from backend.app.config import Settings
from backend.app.database import Database


bearer = HTTPBearer(auto_error=False)
PASSWORD_ITERATIONS = 310_000
SESSION_COOKIE = "urpdesk_session"
CSRF_COOKIE = "urpdesk_csrf"


@dataclass(frozen=True)
class Actor:
    role: str
    actor_id: str
    name: str | None = None


def hash_password(password: str, salt: bytes | None = None) -> tuple[str, str]:
    salt = salt or secrets.token_bytes(16)
    password_hash = hashlib.pbkdf2_hmac(
        "sha256", password.encode("utf-8"), salt, PASSWORD_ITERATIONS
    )
    return salt.hex(), password_hash.hex()


def verify_password(password: str, salt: str, expected_hash: str) -> bool:
    _, password_hash = hash_password(password, bytes.fromhex(salt))
    return secrets.compare_digest(password_hash, expected_hash)


def actor_dependency(settings: Settings, database: Database):
    async def get_actor(
        request: Request,
        credentials: HTTPAuthorizationCredentials | None = Depends(bearer),
    ) -> Actor:
        token = (
            credentials.credentials
            if credentials is not None
            else request.cookies.get(SESSION_COOKIE)
        )
        if token is None:
            raise HTTPException(status_code=401, detail="Se requiere un token Bearer.")
        for configured_token, (role, actor_id) in settings.tokens.items():
            if secrets.compare_digest(token, configured_token):
                actor = Actor(role=role, actor_id=actor_id)
                break
        else:
            token_hash = hashlib.sha256(token.encode("utf-8")).hexdigest()
            with database.connect() as connection:
                row = connection.execute(
                    """
                    SELECT users.role, users.user_id, users.nombre
                    FROM sessions
                    JOIN users ON users.user_id = sessions.user_id
                    WHERE sessions.token_hash=? AND users.activo=1
                        AND sessions.expires_at>?
                    """,
                    (token_hash, datetime.now(timezone.utc).isoformat()),
                ).fetchone()
            if row is None:
                raise HTTPException(status_code=401, detail="Token inválido.")
            actor = Actor(
                role=row["role"], actor_id=row["user_id"], name=row["nombre"]
            )

        if credentials is None and request.method not in {"GET", "HEAD", "OPTIONS"}:
            csrf_cookie = request.cookies.get(CSRF_COOKIE)
            csrf_header = request.headers.get("X-CSRF-Token")
            if (
                not csrf_cookie
                or not csrf_header
                or not secrets.compare_digest(csrf_cookie, csrf_header)
            ):
                raise HTTPException(status_code=403, detail="Token CSRF inválido.")
        return actor

    return get_actor


def require_role(actor: Actor, *allowed_roles: str) -> None:
    if actor.role not in allowed_roles:
        raise HTTPException(status_code=403, detail="No tienes permiso para esta operación.")
