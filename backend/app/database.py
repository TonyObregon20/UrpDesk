import json
import sqlite3
from pathlib import Path
from typing import Any

from backend.app.time_utils import timestamp_in_peru


class DatabaseConnection:
    def __init__(self, connection, dialect: str):
        self.connection = connection
        self.dialect = dialect

    def __enter__(self):
        return self

    def __exit__(self, exc_type, exc_value, traceback):
        try:
            return self.connection.__exit__(exc_type, exc_value, traceback)
        finally:
            if self.dialect == "sqlite":
                self.connection.close()

    def execute(self, query: str, parameters=()):
        if self.dialect == "postgresql":
            query = query.replace("?", "%s")
        return self.connection.execute(query, parameters)

    def executemany(self, query: str, parameters):
        if self.dialect == "postgresql":
            query = query.replace("?", "%s")
            cursor = self.connection.cursor()
            cursor.executemany(query, parameters)
            return cursor
        return self.connection.executemany(query, parameters)


class Database:
    def __init__(self, path: str):
        self.path = path
        self.dialect = (
            "postgresql"
            if path.startswith(("postgres://", "postgresql://"))
            else "sqlite"
        )
        if self.dialect == "sqlite" and path != ":memory:":
            Path(path).parent.mkdir(parents=True, exist_ok=True)
        self.initialize()

    def connect(self) -> DatabaseConnection:
        if self.dialect == "sqlite":
            connection = sqlite3.connect(self.path, timeout=10)
            connection.row_factory = sqlite3.Row
            connection.execute("PRAGMA foreign_keys = ON")
        else:
            import psycopg
            from psycopg.rows import dict_row

            connection = psycopg.connect(
                self.path,
                connect_timeout=10,
                row_factory=dict_row,
            )
        return DatabaseConnection(connection, self.dialect)

    def initialize(self) -> None:
        if self.dialect == "sqlite":
            event_id_type = "INTEGER PRIMARY KEY AUTOINCREMENT"
            notification_id_type = "INTEGER PRIMARY KEY AUTOINCREMENT"
        else:
            event_id_type = "BIGSERIAL PRIMARY KEY"
            notification_id_type = "BIGSERIAL PRIMARY KEY"

        schema = [
            """
            CREATE TABLE IF NOT EXISTS tickets (
                ticket_id TEXT PRIMARY KEY,
                trace_id TEXT NOT NULL UNIQUE,
                solicitante_id TEXT NOT NULL,
                ubicacion_json TEXT NOT NULL,
                asunto TEXT NOT NULL,
                descripcion TEXT NOT NULL,
                categoria TEXT,
                prioridad TEXT,
                motivo_prioridad TEXT,
                motivo_revision TEXT,
                estado TEXT NOT NULL,
                requiere_atencion_presencial INTEGER,
                respuesta TEXT,
                error_procesamiento TEXT,
                clasificacion_json TEXT,
                documentacion_json TEXT,
                diagnostico_json TEXT,
                propuesta_json TEXT,
                asignado_a TEXT,
                creado_en TEXT NOT NULL,
                actualizado_en TEXT NOT NULL
            )
            """,
            f"""
            CREATE TABLE IF NOT EXISTS ticket_events (
                event_id {event_id_type},
                ticket_id TEXT NOT NULL REFERENCES tickets(ticket_id),
                creado_en TEXT NOT NULL,
                tipo TEXT NOT NULL,
                actor_id TEXT NOT NULL,
                detalle_json TEXT NOT NULL
            )
            """,
            """
            CREATE TABLE IF NOT EXISTS users (
                user_id TEXT PRIMARY KEY,
                username TEXT NOT NULL,
                nombre TEXT NOT NULL,
                role TEXT NOT NULL CHECK (role IN ('student', 'tutor', 'intern')),
                password_hash TEXT NOT NULL,
                salt TEXT NOT NULL,
                activo INTEGER NOT NULL DEFAULT 1,
                creado_en TEXT NOT NULL
            )
            """,
            """
            CREATE TABLE IF NOT EXISTS sessions (
                token_hash TEXT PRIMARY KEY,
                user_id TEXT NOT NULL REFERENCES users(user_id) ON DELETE CASCADE,
                creado_en TEXT NOT NULL,
                expires_at TEXT NOT NULL
            )
            """,
            f"""
            CREATE TABLE IF NOT EXISTS notifications (
                notification_id {notification_id_type},
                user_id TEXT NOT NULL REFERENCES users(user_id) ON DELETE CASCADE,
                ticket_id TEXT NOT NULL REFERENCES tickets(ticket_id) ON DELETE CASCADE,
                title TEXT NOT NULL,
                message TEXT NOT NULL,
                creado_en TEXT NOT NULL,
                leido_en TEXT
            )
            """,
            """
            CREATE UNIQUE INDEX IF NOT EXISTS users_username_lower_uq
            ON users(lower(username))
            """,
        ]
        with self.connect() as connection:
            for statement in schema:
                connection.execute(statement)

            ticket_columns = self._columns(connection, "tickets")
            if "motivo_revision" not in ticket_columns:
                connection.execute(
                    "ALTER TABLE tickets ADD COLUMN motivo_revision TEXT"
                )

            connection.execute(
                """
                UPDATE tickets
                SET estado=?, motivo_revision=?,
                    respuesta=?
                WHERE estado=? AND error_procesamiento IS NOT NULL
                    AND respuesta IS NULL AND clasificacion_json IS NULL
                """,
                (
                    "PENDIENTE_APROBACION_TUTOR",
                    "La investigación automática falló y requiere revisión manual.",
                    "No pudimos analizar automáticamente el ticket. "
                    "Fue enviado al tutor para revisión.",
                    "ESCALADO",
                ),
            )

            session_columns = self._columns(connection, "sessions")
            if "expires_at" not in session_columns:
                connection.execute("ALTER TABLE sessions ADD COLUMN expires_at TEXT")
                connection.execute(
                    "UPDATE sessions SET expires_at=creado_en WHERE expires_at IS NULL"
                )
        self._migrate_timestamps_to_peru()

    def _migrate_timestamps_to_peru(self) -> None:
        timestamp_columns = {
            "tickets": ("ticket_id", ("creado_en", "actualizado_en")),
            "ticket_events": ("event_id", ("creado_en",)),
            "users": ("user_id", ("creado_en",)),
            "sessions": ("token_hash", ("creado_en", "expires_at")),
            "notifications": ("notification_id", ("creado_en", "leido_en")),
        }
        with self.connect() as connection:
            for table, (primary_key, columns) in timestamp_columns.items():
                selected_columns = ", ".join((primary_key, *columns))
                rows = connection.execute(
                    f"SELECT {selected_columns} FROM {table}"
                ).fetchall()
                for row in rows:
                    updates = {}
                    for column in columns:
                        value = row[column]
                        if value is not None:
                            normalized = timestamp_in_peru(value)
                            if normalized != value:
                                updates[column] = normalized
                    if updates:
                        set_clause = ", ".join(
                            f"{column}=?" for column in updates
                        )
                        connection.execute(
                            f"UPDATE {table} SET {set_clause} WHERE {primary_key}=?",
                            (*updates.values(), row[primary_key]),
                        )

    def _columns(self, connection: DatabaseConnection, table: str) -> set[str]:
        if self.dialect == "sqlite":
            rows = connection.execute(f"PRAGMA table_info({table})").fetchall()
            return {row["name"] for row in rows}
        rows = connection.execute(
            """
            SELECT column_name FROM information_schema.columns
            WHERE table_schema=current_schema() AND table_name=?
            """,
            (table,),
        ).fetchall()
        return {row["column_name"] for row in rows}

    def begin_write(self, connection: DatabaseConnection) -> None:
        if self.dialect == "sqlite":
            connection.execute("BEGIN IMMEDIATE")
        else:
            connection.execute("BEGIN")
            connection.execute("LOCK TABLE users IN SHARE ROW EXCLUSIVE MODE")

    @property
    def integrity_errors(self) -> tuple[type[Exception], ...]:
        if self.dialect == "sqlite":
            return (sqlite3.IntegrityError,)
        import psycopg

        return (psycopg.IntegrityError,)

    @staticmethod
    def is_username_conflict(error: Exception) -> bool:
        constraint_name = getattr(getattr(error, "diag", None), "constraint_name", None)
        message = str(error)
        return (
            constraint_name == "users_username_lower_uq"
            or "users.username" in message
            or "users_username_lower_uq" in message
        )

    def reset_sequences(self, connection: DatabaseConnection) -> None:
        if self.dialect != "postgresql":
            return
        for table, column in (
            ("ticket_events", "event_id"),
            ("notifications", "notification_id"),
        ):
            connection.execute(
                f"""
                SELECT setval(
                    pg_get_serial_sequence('{table}', '{column}'),
                    COALESCE(MAX({column}), 1),
                    MAX({column}) IS NOT NULL
                )
                FROM {table}
                """
            )

    @staticmethod
    def encode(value: Any) -> str:
        return json.dumps(value, ensure_ascii=False)

    @staticmethod
    def decode(value: str) -> Any:
        return json.loads(value)
