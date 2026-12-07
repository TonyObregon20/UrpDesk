import argparse
import sqlite3
from pathlib import Path

from backend.app.config import ROOT_DIR, get_settings
from backend.app.database import Database
from backend.app.time_utils import timestamp_in_peru


TIMESTAMP_COLUMNS = {
    "users": {"creado_en"},
    "tickets": {"creado_en", "actualizado_en"},
    "ticket_events": {"creado_en"},
    "sessions": {"creado_en", "expires_at"},
    "notifications": {"creado_en", "leido_en"},
}

TABLE_COLUMNS = {
    "users": (
        "user_id",
        "username",
        "nombre",
        "role",
        "password_hash",
        "salt",
        "activo",
        "creado_en",
    ),
    "tickets": (
        "ticket_id",
        "trace_id",
        "solicitante_id",
        "ubicacion_json",
        "asunto",
        "descripcion",
        "categoria",
        "prioridad",
        "motivo_prioridad",
        "motivo_revision",
        "estado",
        "requiere_atencion_presencial",
        "respuesta",
        "error_procesamiento",
        "clasificacion_json",
        "documentacion_json",
        "diagnostico_json",
        "propuesta_json",
        "asignado_a",
        "creado_en",
        "actualizado_en",
    ),
    "ticket_events": (
        "event_id",
        "ticket_id",
        "creado_en",
        "tipo",
        "actor_id",
        "detalle_json",
    ),
    "sessions": ("token_hash", "user_id", "creado_en", "expires_at"),
    "notifications": (
        "notification_id",
        "user_id",
        "ticket_id",
        "title",
        "message",
        "creado_en",
        "leido_en",
    ),
}


def migrate(sqlite_path: Path, database: Database) -> dict[str, int]:
    if database.dialect != "postgresql":
        raise ValueError("La base destino debe ser PostgreSQL (DATABASE_URL).")
    if not sqlite_path.is_file():
        raise FileNotFoundError(f"No se encontró la base SQLite: {sqlite_path}")

    source = sqlite3.connect(f"{sqlite_path.resolve().as_uri()}?mode=ro", uri=True)
    source.row_factory = sqlite3.Row
    try:
        source_data = {}
        for table, columns in TABLE_COLUMNS.items():
            available_columns = {
                row["name"]
                for row in source.execute(f"PRAGMA table_info({table})").fetchall()
            }
            if not available_columns:
                raise RuntimeError(f"La tabla {table} no existe en SQLite.")
            rows = source.execute(f"SELECT * FROM {table}").fetchall()
            source_data[table] = [
                _row_values(table, columns, available_columns, row) for row in rows
            ]
    finally:
        source.close()

    counts = {table: len(rows) for table, rows in source_data.items()}
    with database.connect() as connection:
        for table in TABLE_COLUMNS:
            row = connection.execute(
                f"SELECT COUNT(*) AS count FROM {table}"
            ).fetchone()
            if row["count"] != 0:
                raise RuntimeError(
                    f"La tabla PostgreSQL {table} ya contiene datos; "
                    "se cancela para evitar duplicados o sobrescrituras."
                )

        for table, columns in TABLE_COLUMNS.items():
            rows = source_data[table]
            if not rows:
                continue
            column_list = ", ".join(columns)
            placeholders = ", ".join("?" for _ in columns)
            connection.executemany(
                f"INSERT INTO {table} ({column_list}) VALUES ({placeholders})",
                rows,
            )
        database.reset_sequences(connection)

    return counts


def _row_values(
    table: str,
    columns: tuple[str, ...],
    available_columns: set[str],
    row: sqlite3.Row,
) -> tuple:
    values = []
    for column in columns:
        if column in available_columns:
            value = row[column]
            if table == "sessions" and column == "expires_at" and value is None:
                value = row["creado_en"]
        elif table == "tickets" and column == "motivo_revision":
            value = None
        elif table == "sessions" and column == "expires_at":
            value = row["creado_en"]
        else:
            raise RuntimeError(
                f"Falta la columna requerida {table}.{column} en SQLite."
            )
        if column in TIMESTAMP_COLUMNS[table] and value is not None:
            value = timestamp_in_peru(value)
        values.append(value)
    return tuple(values)


def main() -> None:
    parser = argparse.ArgumentParser(
        description="Copia los datos de support.db a una base PostgreSQL vacía."
    )
    parser.add_argument(
        "--sqlite",
        type=Path,
        default=ROOT_DIR / "support.db",
        help="Ruta del archivo SQLite de origen (por defecto: support.db).",
    )
    args = parser.parse_args()

    settings = get_settings()
    database = Database(settings.database_url)
    counts = migrate(args.sqlite, database)
    for table, count in counts.items():
        print(f"{table}: {count} registros migrados")
    print("Migración completada. El archivo SQLite original no fue modificado.")


if __name__ == "__main__":
    main()
