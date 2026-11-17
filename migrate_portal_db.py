import argparse
import os
import sqlite3
from pathlib import Path

from dotenv import load_dotenv

load_dotenv()

import portal_db


TABLES = (
    "users",
    "login_attempts",
    "permission_requests",
    "incapacity_requests",
    "employee_service_requests",
)


def migrate(source_path: Path) -> dict[str, int]:
    if not os.environ.get("PORTAL_DATABASE_URL"):
        raise RuntimeError("Defina PORTAL_DATABASE_URL antes de migrar.")
    if not source_path.is_file():
        raise FileNotFoundError(f"No se encontró la base SQLite: {source_path}")

    original_path = portal_db.DB_PATH
    try:
        portal_db.DB_PATH = source_path
        portal_db.init_sqlite_db()
    finally:
        portal_db.DB_PATH = original_path

    source = sqlite3.connect(source_path)
    source.row_factory = sqlite3.Row
    try:
        portal_db.init_postgres_db()
        with portal_db.connection_scope() as target:
            populated_tables = [
                table
                for table in TABLES
                if target.execute(f"SELECT COUNT(*) FROM {table}").fetchone()[0]
            ]
            if populated_tables:
                raise RuntimeError(
                    "La migración se detuvo porque estas tablas PostgreSQL ya "
                    f"contienen datos: {', '.join(populated_tables)}. "
                    "Use una base destino vacía para evitar duplicados."
                )

            counts = {}
            for table in TABLES:
                cursor = source.execute(f"SELECT * FROM {table}")
                columns = [column[0] for column in cursor.description]
                rows = cursor.fetchall()
                counts[table] = len(rows)
                if rows:
                    column_list = ", ".join(columns)
                    placeholders = ", ".join("?" for _ in columns)
                    target.executemany(
                        f"INSERT INTO {table} ({column_list}) "
                        f"VALUES ({placeholders})",
                        [tuple(row) for row in rows],
                    )
                target.execute(
                    "SELECT setval(pg_get_serial_sequence(?, 'id'), "
                    "COALESCE(MAX(id), 1), MAX(id) IS NOT NULL) "
                    f"FROM {table}",
                    (table,),
                )
        return counts
    finally:
        source.close()


def main() -> None:
    parser = argparse.ArgumentParser(
        description="Copiar registros del portal desde SQLite a PostgreSQL."
    )
    parser.add_argument(
        "sqlite_path",
        nargs="?",
        type=Path,
        default=portal_db.DB_PATH,
        help="Ruta a la base SQLite de origen.",
    )
    args = parser.parse_args()
    counts = migrate(args.sqlite_path.resolve())
    print("Migración completada:")
    for table, count in counts.items():
        print(f"  {table}: {count}")


if __name__ == "__main__":
    main()
