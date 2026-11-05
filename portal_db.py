import os
import sqlite3
from contextlib import contextmanager
from pathlib import Path
from typing import Iterator


BASE_DIR = Path(__file__).resolve().parent
DB_PATH = Path(
    os.environ.get("PORTAL_DB_PATH", BASE_DIR / "instance" / "portal_th.db")
)


def get_connection() -> sqlite3.Connection:
    DB_PATH.parent.mkdir(parents=True, exist_ok=True)
    connection = sqlite3.connect(DB_PATH, timeout=5)
    connection.row_factory = sqlite3.Row
    connection.execute("PRAGMA foreign_keys = ON")
    return connection


@contextmanager
def connection_scope() -> Iterator[sqlite3.Connection]:
    connection = get_connection()
    try:
        with connection:
            yield connection
    finally:
        connection.close()


def init_db() -> None:
    connection = get_connection()
    try:
        connection.execute("PRAGMA foreign_keys = OFF")
        with connection:
            connection.executescript(
                """
                CREATE TABLE IF NOT EXISTS users (
                    id INTEGER PRIMARY KEY AUTOINCREMENT,
                    cedula TEXT NOT NULL UNIQUE,
                    nombre TEXT NOT NULL,
                    role TEXT NOT NULL
                        CHECK (role IN ('admin', 'th', 'employee', 'payroll')),
                    password_hash TEXT NOT NULL,
                    active INTEGER NOT NULL DEFAULT 1 CHECK (active IN (0, 1)),
                    created_at TEXT NOT NULL DEFAULT CURRENT_TIMESTAMP,
                    area TEXT NOT NULL DEFAULT '',
                    must_change_password INTEGER NOT NULL DEFAULT 0
                        CHECK (must_change_password IN (0, 1))
                );

                CREATE TABLE IF NOT EXISTS login_attempts (
                    id INTEGER PRIMARY KEY AUTOINCREMENT,
                    username TEXT NOT NULL,
                    remote_addr TEXT NOT NULL,
                    attempted_at TEXT NOT NULL DEFAULT CURRENT_TIMESTAMP
                );

                CREATE INDEX IF NOT EXISTS idx_login_attempts_time
                    ON login_attempts(attempted_at);
                """
            )
            user_table_sql = connection.execute(
                "SELECT sql FROM sqlite_master WHERE type = 'table' AND name = 'users'"
            ).fetchone()[0]
            user_columns = {
                row["name"]
                for row in connection.execute("PRAGMA table_info(users)").fetchall()
            }
            if "'th'" not in user_table_sql or "area" not in user_columns:
                area_value = "area" if "area" in user_columns else "''"
                must_change_value = (
                    "must_change_password"
                    if "must_change_password" in user_columns
                    else "0"
                )
                connection.execute(
                    """
                    CREATE TABLE users_new (
                        id INTEGER PRIMARY KEY AUTOINCREMENT,
                        cedula TEXT NOT NULL UNIQUE,
                        nombre TEXT NOT NULL,
                        role TEXT NOT NULL CHECK (
                            role IN ('admin', 'th', 'employee', 'payroll')
                        ),
                        password_hash TEXT NOT NULL,
                        active INTEGER NOT NULL DEFAULT 1 CHECK (active IN (0, 1)),
                        created_at TEXT NOT NULL DEFAULT CURRENT_TIMESTAMP,
                        area TEXT NOT NULL DEFAULT '',
                        must_change_password INTEGER NOT NULL DEFAULT 0
                            CHECK (must_change_password IN (0, 1))
                    )
                    """
                )
                connection.execute(
                    f"""
                    INSERT INTO users_new
                        (id, cedula, nombre, role, password_hash, active,
                         created_at, area, must_change_password)
                    SELECT id, cedula, nombre, role, password_hash, active,
                           created_at, {area_value}, {must_change_value}
                    FROM users
                    """
                )
                connection.execute("DROP TABLE users")
                connection.execute("ALTER TABLE users_new RENAME TO users")
            elif "must_change_password" not in user_columns:
                connection.execute(
                    """
                    ALTER TABLE users
                    ADD COLUMN must_change_password INTEGER NOT NULL DEFAULT 0
                        CHECK (must_change_password IN (0, 1))
                    """
                )

            connection.executescript(
                """
                CREATE TABLE IF NOT EXISTS permission_requests (
                id INTEGER PRIMARY KEY AUTOINCREMENT,
                employee_id INTEGER NOT NULL REFERENCES users(id),
                requested_date TEXT NOT NULL,
                start_time TEXT NOT NULL,
                end_time TEXT NOT NULL,
                duration_hours REAL NOT NULL,
                reason_type TEXT NOT NULL
                    CHECK (reason_type IN (
                        'Cita médica', 'Personal', 'Calamidad doméstica', 'Otro'
                    )),
                reason_detail TEXT NOT NULL,
                support_name TEXT,
                support_path TEXT,
                status TEXT NOT NULL DEFAULT 'pending'
                    CHECK (status IN (
                        'pending', 'payroll_pending', 'rejected', 'completed'
                    )),
                payroll_discount INTEGER
                    CHECK (payroll_discount IN (0, 1) OR payroll_discount IS NULL),
                hr_reviewer_id INTEGER REFERENCES users(id),
                hr_reviewed_at TEXT,
                hr_note TEXT,
                payroll_processor_id INTEGER REFERENCES users(id),
                payroll_processed_at TEXT,
                payroll_note TEXT,
                created_at TEXT NOT NULL DEFAULT CURRENT_TIMESTAMP
            );

            CREATE INDEX IF NOT EXISTS idx_permission_requests_employee
                ON permission_requests(employee_id, created_at);
            CREATE INDEX IF NOT EXISTS idx_permission_requests_status
                ON permission_requests(status, created_at);

            CREATE TABLE IF NOT EXISTS incapacity_requests (
                id INTEGER PRIMARY KEY AUTOINCREMENT,
                employee_id INTEGER NOT NULL REFERENCES users(id),
                start_date TEXT NOT NULL,
                end_date TEXT NOT NULL,
                duration_days INTEGER NOT NULL CHECK (duration_days > 0),
                health_provider TEXT NOT NULL DEFAULT '',
                observations TEXT NOT NULL DEFAULT '',
                support_name TEXT NOT NULL,
                support_path TEXT NOT NULL,
                status TEXT NOT NULL DEFAULT 'pending'
                    CHECK (status IN (
                        'pending', 'payroll_pending', 'rejected', 'completed'
                    )),
                hr_reviewer_id INTEGER REFERENCES users(id),
                hr_reviewed_at TEXT,
                hr_note TEXT,
                payroll_processor_id INTEGER REFERENCES users(id),
                payroll_processed_at TEXT,
                payroll_note TEXT,
                created_at TEXT NOT NULL DEFAULT CURRENT_TIMESTAMP
            );

            CREATE INDEX IF NOT EXISTS idx_incapacity_requests_employee
                ON incapacity_requests(employee_id, created_at);
            CREATE INDEX IF NOT EXISTS idx_incapacity_requests_status
                ON incapacity_requests(status, created_at);

            CREATE TABLE IF NOT EXISTS employee_service_requests (
                id INTEGER PRIMARY KEY AUTOINCREMENT,
                employee_id INTEGER NOT NULL REFERENCES users(id),
                request_type TEXT NOT NULL
                    CHECK (request_type IN ('labor_certificate', 'payslip')),
                purpose TEXT NOT NULL DEFAULT '',
                payroll_month INTEGER,
                payroll_year INTEGER,
                status TEXT NOT NULL DEFAULT 'pending'
                    CHECK (status IN ('pending', 'completed')),
                processor_id INTEGER REFERENCES users(id),
                processed_at TEXT,
                processor_note TEXT,
                document_name TEXT,
                document_path TEXT,
                created_at TEXT NOT NULL DEFAULT CURRENT_TIMESTAMP,
                CHECK (
                    (request_type = 'labor_certificate'
                        AND payroll_month IS NULL AND payroll_year IS NULL)
                    OR
                    (request_type = 'payslip'
                        AND payroll_month BETWEEN 1 AND 12
                        AND payroll_year BETWEEN 2000 AND 9999)
                )
            );

            CREATE INDEX IF NOT EXISTS idx_employee_service_requests_queue
                ON employee_service_requests(request_type, status, created_at);
            CREATE INDEX IF NOT EXISTS idx_employee_service_requests_employee
                ON employee_service_requests(employee_id, created_at);
            """
            )
            foreign_key_errors = connection.execute(
                "PRAGMA foreign_key_check"
            ).fetchall()
            if foreign_key_errors:
                raise sqlite3.IntegrityError(
                    "La migración de usuarios dejó referencias incompletas."
                )
    finally:
        connection.close()


def get_user_by_id(user_id: int) -> sqlite3.Row | None:
    with connection_scope() as connection:
        return connection.execute(
            """
            SELECT id, cedula, nombre, role, area, password_hash, active,
                   must_change_password
            FROM users
            WHERE id = ?
            """,
            (user_id,),
        ).fetchone()


def get_user_by_cedula(cedula: str) -> sqlite3.Row | None:
    with connection_scope() as connection:
        return connection.execute(
            """
            SELECT id, cedula, nombre, role, area, password_hash, active,
                   must_change_password
            FROM users
            WHERE cedula = ?
            """,
            (cedula,),
        ).fetchone()


def count_recent_failed_attempts(
    username: str, remote_addr: str, since: str
) -> int:
    with connection_scope() as connection:
        result = connection.execute(
            """
            SELECT COUNT(*)
            FROM login_attempts
            WHERE attempted_at >= ?
              AND (username = ? OR remote_addr = ?)
            """,
            (since, username, remote_addr),
        ).fetchone()
    return int(result[0])


def record_failed_login(username: str, remote_addr: str) -> None:
    with connection_scope() as connection:
        connection.execute(
            "DELETE FROM login_attempts WHERE attempted_at < datetime('now', '-1 day')"
        )
        connection.execute(
            """
            INSERT INTO login_attempts (username, remote_addr)
            VALUES (?, ?)
            """,
            (username, remote_addr),
        )


def clear_login_attempts(username: str) -> None:
    with connection_scope() as connection:
        connection.execute(
            """
            DELETE FROM login_attempts
            WHERE username = ?
            """,
            (username,),
        )


def create_user(
    cedula: str,
    nombre: str,
    role: str,
    password_hash: str,
    area: str = "",
    must_change_password: bool = False,
) -> int:
    with connection_scope() as connection:
        cursor = connection.execute(
            """
            INSERT INTO users
                (cedula, nombre, role, password_hash, area, must_change_password)
            VALUES (?, ?, ?, ?, ?, ?)
            """,
            (
                cedula,
                nombre,
                role,
                password_hash,
                area,
                int(must_change_password),
            ),
        )
        return int(cursor.lastrowid)


def update_user_password(user_id: int, password_hash: str) -> None:
    with connection_scope() as connection:
        connection.execute(
            """
            UPDATE users
            SET password_hash = ?, must_change_password = 0
            WHERE id = ?
            """,
            (password_hash, user_id),
        )


def create_permission_request(
    employee_id: int,
    requested_date: str,
    start_time: str,
    end_time: str,
    duration_hours: float,
    reason_type: str,
    reason_detail: str,
    support_name: str | None,
    support_path: str | None,
) -> int:
    with connection_scope() as connection:
        cursor = connection.execute(
            """
            INSERT INTO permission_requests (
                employee_id, requested_date, start_time, end_time,
                duration_hours, reason_type, reason_detail,
                support_name, support_path
            )
            VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?)
            """,
            (
                employee_id,
                requested_date,
                start_time,
                end_time,
                duration_hours,
                reason_type,
                reason_detail,
                support_name,
                support_path,
            ),
        )
        return int(cursor.lastrowid)


def create_incapacity_request(
    employee_id: int,
    start_date: str,
    end_date: str,
    duration_days: int,
    health_provider: str,
    observations: str,
    support_name: str,
    support_path: str,
) -> int:
    with connection_scope() as connection:
        cursor = connection.execute(
            """
            INSERT INTO incapacity_requests (
                employee_id, start_date, end_date, duration_days,
                health_provider, observations, support_name, support_path
            )
            VALUES (?, ?, ?, ?, ?, ?, ?, ?)
            """,
            (
                employee_id,
                start_date,
                end_date,
                duration_days,
                health_provider,
                observations,
                support_name,
                support_path,
            ),
        )
        return int(cursor.lastrowid)


def create_employee_service_request(
    employee_id: int,
    request_type: str,
    purpose: str = "",
    payroll_month: int | None = None,
    payroll_year: int | None = None,
) -> int:
    with connection_scope() as connection:
        cursor = connection.execute(
            """
            INSERT INTO employee_service_requests (
                employee_id, request_type, purpose, payroll_month, payroll_year
            )
            VALUES (?, ?, ?, ?, ?)
            """,
            (employee_id, request_type, purpose, payroll_month, payroll_year),
        )
        return int(cursor.lastrowid)


def fetch_employee_service_requests(where_clause: str, parameters: tuple = ()):
    with connection_scope() as connection:
        return connection.execute(
            f"""
            SELECT sr.*, employee.nombre AS employee_name,
                   employee.cedula AS employee_cedula,
                   employee.area AS employee_area,
                   processor.nombre AS processor_name
            FROM employee_service_requests sr
            JOIN users employee ON employee.id = sr.employee_id
            LEFT JOIN users processor ON processor.id = sr.processor_id
            {where_clause}
            ORDER BY sr.created_at DESC, sr.id DESC
            """,
            parameters,
        ).fetchall()


def fetch_incapacity_requests(
    where_clause: str, parameters: tuple = (), include_sensitive: bool = True
):
    incapacity_columns = (
        "ir.*"
        if include_sensitive
        else """
        ir.id, ir.employee_id, ir.start_date, ir.end_date, ir.duration_days,
        ir.status, ir.hr_reviewer_id, ir.hr_reviewed_at,
        ir.payroll_processor_id, ir.payroll_processed_at, ir.payroll_note,
        ir.created_at
        """
    )
    with connection_scope() as connection:
        return connection.execute(
            f"""
            SELECT {incapacity_columns}, employee.nombre AS employee_name,
                   employee.cedula AS employee_cedula,
                   employee.area AS employee_area,
                   reviewer.nombre AS reviewer_name,
                   processor.nombre AS processor_name
            FROM incapacity_requests ir
            JOIN users employee ON employee.id = ir.employee_id
            LEFT JOIN users reviewer ON reviewer.id = ir.hr_reviewer_id
            LEFT JOIN users processor ON processor.id = ir.payroll_processor_id
            {where_clause}
            ORDER BY ir.created_at DESC, ir.id DESC
            """,
            parameters,
        ).fetchall()
