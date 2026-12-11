import argparse
import hmac
import logging
import os
import re
import secrets
import uuid
from datetime import date, timedelta
from functools import wraps
from getpass import getpass
from pathlib import Path
from urllib.parse import urlparse

from dotenv import load_dotenv

load_dotenv()

from flask import Flask, abort, g, redirect, request, session, url_for
from werkzeug.security import generate_password_hash
from waitress import serve

from portal_db import (
    IntegrityError,
    connection_scope,
    create_user,
    get_user_by_id,
    get_user_by_cedula,
    get_user_modules,
    init_db,
    update_user_email,
    update_user_password,
)

logging.basicConfig(level=logging.INFO)

BASE_DIRECTORY = Path(__file__).resolve().parent.parent
app = Flask(__name__, root_path=str(BASE_DIRECTORY))
EMPLOYEE_ONLY_ENDPOINTS = frozenset(
    {
        "change_password",
        "area_manager_permissions",
        "area_manager_review_permission",
        "employee_incapacities",
        "employee_permissions",
        "employee_service_request_document",
        "employee_service_requests",
        "health",
        "home",
        "incapacity_support",
        "login",
        "logout",
        "permission_support",
        "static",
    }
)

# ── Filtro Jinja2: fecha legible ──────────────────────────────────────────────
_MONTH_NAMES = (
    "", "ene.", "feb.", "mar.", "abr.", "may.", "jun.",
    "jul.", "ago.", "sep.", "oct.", "nov.", "dic.",
)

@app.template_filter("fecha")
def format_fecha(value: str | None) -> str:
    """Convierte 'YYYY-MM-DD' o 'YYYY-MM-DDTHH:MM:SS' a formato legible.
    Ejemplos: '2026-11-05' → '5 nov. 2026'
              '2026-11-05T10:32:00' → '5 nov. 2026, 10:32'
    Devuelve '—' si el valor está vacío."""
    if not value:
        return "—"
    try:
        raw = str(value)
        # Separar fecha y hora (acepta T o espacio como separador)
        date_part = raw[:10]
        time_part = raw[11:16] if len(raw) > 10 else ""
        d = date.fromisoformat(date_part)
        formatted = f"{d.day} {_MONTH_NAMES[d.month]} {d.year}"
        if time_part:
            formatted += f", {time_part}"
        return formatted
    except (ValueError, IndexError):
        return str(value)


@app.template_filter("nombre_saludo")
def format_nombre_saludo(value: str | None) -> str:
    parts = value.split() if value else []
    if not parts:
        return ""

    if len(parts) == 1:
        return parts[0].title()
    if len(parts) >= 3:
        first_name = parts[2]
        surname = parts[0]
    else:
        first_name = parts[1]
        surname = parts[0]

    return f"{first_name.title()} {surname.title()}"


@app.template_filter("nombre_firma")
def format_nombre_firma(value: str | None) -> str:
    parts = value.split() if value else []
    if not parts:
        return ""
    if len(parts) == 1:
        return parts[0].title()
    if len(parts) >= 3:
        first_name = parts[2]
        surname = parts[0]
    else:
        first_name = parts[1]
        surname = parts[0]
    return f"{surname.title()} {first_name[0].upper()}."


secret_key = os.environ.get("PORTAL_SECRET_KEY")
if not secret_key or len(secret_key) < 32:
    raise RuntimeError(
        "Defina PORTAL_SECRET_KEY con al menos 32 caracteres en el archivo .env."
    )
app.secret_key = secret_key
employee_only_mode = (
    os.environ.get("PORTAL_EMPLOYEE_ONLY", "false").strip().lower() == "true"
)
app.config.update(
    EMPLOYEE_ONLY_MODE=employee_only_mode,
    SESSION_COOKIE_NAME=(
        "portal_employee_session" if employee_only_mode else "session"
    ),
    SESSION_COOKIE_HTTPONLY=True,
    SESSION_COOKIE_SAMESITE="Lax",
    SESSION_COOKIE_SECURE=os.environ.get(
        "PORTAL_COOKIE_SECURE", "false"
    ).lower()
    == "true",
    PERMANENT_SESSION_LIFETIME=timedelta(minutes=60),
    MAX_CONTENT_LENGTH=10 * 1024 * 1024,
)

MAX_LOGIN_ATTEMPTS = 5
LOCKOUT_MINUTES = 15
MAX_SUPPORT_BYTES = 9 * 1024 * 1024
CEDULA_PATTERN = re.compile(r"^[0-9]{4,20}$")
EMAIL_PATTERN = re.compile(r"^[^@\s]+@[^@\s]+\.[^@\s]+$")
INTERNAL_LOGIN_MODULES = frozenset({"admin", "payroll", "th"})
PERMISSION_REASONS = (
    "Cita médica",
    "Personal",
    "Calamidad doméstica",
    "Otro",
)
SUPPORT_DIRECTORY = Path(
    os.environ.get(
        "PORTAL_SUPPORTS_DIR",
        BASE_DIRECTORY / "instance" / "soportes_permisos",
    )
).resolve()
INCAPACITY_SUPPORT_DIRECTORY = Path(
    os.environ.get(
        "PORTAL_INCAPACITY_SUPPORTS_DIR",
        BASE_DIRECTORY
        / "instance"
        / "soportes_incapacidades",
    )
).resolve()
EMPLOYEE_REQUEST_DOCUMENT_DIRECTORY = Path(
    os.environ.get(
        "PORTAL_EMPLOYEE_REQUEST_DOCUMENTS_DIR",
        BASE_DIRECTORY
        / "instance"
        / "documentos_solicitudes",
    )
).resolve()
DUMMY_PASSWORD_HASH = generate_password_hash(secrets.token_urlsafe(24))
init_db()


def valid_module_url(value: str) -> str:
    parsed = urlparse(value)
    if parsed.scheme not in {"http", "https"} or not parsed.netloc:
        return ""
    return value


@app.before_request
def load_user_and_check_csrf():
    user_id = session.get("user_id")
    g.user = get_user_by_id(user_id) if isinstance(user_id, int) else None
    g.user_modules = get_user_modules(user_id) if g.user else []
    g.active_module = session.get("active_module")
    if g.active_module not in g.user_modules:
        g.active_module = None
        session.pop("active_module", None)
    if len(g.user_modules) == 1:
        g.active_module = g.user_modules[0]
        session["active_module"] = g.active_module
    if user_id is not None and (
        g.user is None
        or not g.user["active"]
        or (
            app.config["EMPLOYEE_ONLY_MODE"]
            and "employee" not in g.user_modules
        )
    ):
        session.clear()
        g.user = None

    if (
        app.config["EMPLOYEE_ONLY_MODE"]
        and request.endpoint not in EMPLOYEE_ONLY_ENDPOINTS
    ):
        abort(404)

    session.setdefault("csrf_token", secrets.token_urlsafe(32))
    if request.method == "POST":
        submitted_token = request.form.get("csrf_token", "")
        if not hmac.compare_digest(
            submitted_token, session.get("csrf_token", "")
        ):
            abort(400, description="La solicitud expiró. Recargue la página.")

    if (
        g.user is not None
        and g.user["must_change_password"]
        and request.endpoint
        not in {
            "change_password",
            "logout",
            "static",
            "health",
        }
    ):
        return redirect(url_for("change_password"))


@app.context_processor
def inject_template_context() -> dict[str, object]:
    return {
        "csrf_token": session.get("csrf_token", ""),
        "current_user": getattr(g, "user", None),
        "g": g,
    }


@app.after_request
def add_security_headers(response):
    response.headers["X-Content-Type-Options"] = "nosniff"
    response.headers["X-Frame-Options"] = "DENY"
    response.headers["Referrer-Policy"] = "same-origin"
    response.headers["Content-Security-Policy"] = (
        "default-src 'self'; style-src 'self'; form-action 'self'; "
        "frame-ancestors 'none'; base-uri 'self'; object-src 'none'"
    )
    return response


def login_required(function):
    @wraps(function)
    def wrapped(*args, **kwargs):
        if g.user is None:
            return redirect(url_for("login"))
        return function(*args, **kwargs)

    return wrapped


def admin_required(function):
    @wraps(function)
    @login_required
    def wrapped(*args, **kwargs):
        if (
            "admin" not in getattr(g, "user_modules", [])
            or g.active_module != "admin"
        ):
            abort(403)
        return function(*args, **kwargs)

    return wrapped


def role_required(*roles):
    def decorate(function):
        @wraps(function)
        def wrapped(*args, **kwargs):
            role_to_module = {
                "employee": "employee",
                "th": "th",
                "payroll": "payroll",
                "admin": "admin",
            }
            allowed_modules = {role_to_module[role] for role in roles}
            if (
                g.active_module not in allowed_modules
                or g.active_module not in getattr(g, "user_modules", [])
            ):
                abort(403)
            return function(*args, **kwargs)

        return wrapped

    return decorate


def fetch_permission_requests(where_clause: str, parameters: tuple = ()):
    with connection_scope() as connection:
        return connection.execute(
            f"""
            SELECT pr.*, employee.nombre AS employee_name,
                   employee.cedula AS employee_cedula,
                   employee.area AS employee_area,
                   reviewer.nombre AS reviewer_name,
                   processor.nombre AS processor_name,
                   assigned_manager.nombre AS assigned_manager_name,
                   previewer.nombre AS previewer_name,
                   manager_reviewer.nombre AS manager_reviewer_name
            FROM permission_requests pr
            JOIN users employee ON employee.id = pr.employee_id
            LEFT JOIN users reviewer ON reviewer.id = pr.hr_reviewer_id
            LEFT JOIN users processor ON processor.id = pr.payroll_processor_id
            LEFT JOIN users assigned_manager
                ON assigned_manager.id = pr.assigned_manager_id
            LEFT JOIN users previewer ON previewer.id = pr.th_previewer_id
            LEFT JOIN users manager_reviewer
                ON manager_reviewer.id = pr.manager_reviewer_id
            {where_clause}
            ORDER BY pr.created_at DESC, pr.id DESC
            """,
            parameters,
        ).fetchall()


def parse_queue_filters(allowed_statuses, default_status="todos"):
    employee = request.args.get("empleado", "").strip()
    date_from = request.args.get("desde", "").strip()
    date_to = request.args.get("hasta", "").strip()
    status = request.args.get("estado", default_status)
    if len(employee) > 100:
        abort(400, description="La búsqueda de empleado no puede superar 100 caracteres.")
    if status not in allowed_statuses:
        abort(400, description="El estado seleccionado no es válido.")
    try:
        if date_from:
            date.fromisoformat(date_from)
        if date_to:
            date.fromisoformat(date_to)
    except ValueError:
        abort(400, description="Ingrese fechas válidas para la búsqueda.")
    if date_from and date_to and date_from > date_to:
        abort(400, description="La fecha inicial no puede ser posterior a la final.")
    return {
        "employee": employee,
        "date_from": date_from,
        "date_to": date_to,
        "status": status,
    }


def build_queue_conditions(
    filters,
    status_field,
    date_start_field,
    date_end_field=None,
):
    conditions = []
    parameters = []
    if filters["employee"]:
        conditions.append(
            "(lower(employee.nombre) LIKE lower(?) "
            "OR lower(employee.cedula) LIKE lower(?))"
        )
        search_value = f"%{filters['employee']}%"
        parameters.extend((search_value, search_value))
    if filters["date_from"]:
        conditions.append(f"{date_end_field or date_start_field} >= ?")
        parameters.append(filters["date_from"])
    if filters["date_to"]:
        conditions.append(f"{date_start_field} <= ?")
        parameters.append(filters["date_to"])
    if filters["status"] != "todos":
        conditions.append(f"{status_field} = ?")
        parameters.append(filters["status"])
    return conditions, tuple(parameters)


def queue_status_options(statuses):
    labels = {
        "todos": "Todos los estados",
        "pending": "Pendiente de atención",
        "payroll_pending": "Pendiente de procesamiento",
        "rejected": "Rechazado",
        "completed": "Procesado",
    }
    return [(status, labels[status]) for status in statuses]


def valid_support_file(upload, support_directory: Path = SUPPORT_DIRECTORY):
    if upload is None or not upload.filename:
        return None

    suffix = Path(upload.filename).suffix.lower()
    if suffix not in {".pdf", ".jpg", ".jpeg", ".png"}:
        return None
    header = upload.stream.read(8)
    upload.stream.seek(0)
    matches_signature = (
        (suffix == ".pdf" and header.startswith(b"%PDF-"))
        or (suffix == ".png" and header.startswith(b"\x89PNG\r\n\x1a\n"))
        or (suffix in {".jpg", ".jpeg"} and header.startswith(b"\xff\xd8\xff"))
    )
    if not matches_signature:
        return None

    support_directory.mkdir(parents=True, exist_ok=True)
    stored_name = f"{uuid.uuid4().hex}{suffix}"
    stored_path = (support_directory / stored_name).resolve()
    if stored_path.parent != support_directory:
        raise ValueError("La ruta del soporte no es válida.")
    upload.save(stored_path)
    if stored_path.stat().st_size > MAX_SUPPORT_BYTES:
        stored_path.unlink()
        return None
    return upload.filename[:255], str(stored_path)


def save_pdf_document(upload):
    if upload is None or not upload.filename:
        return None
    if Path(upload.filename).suffix.lower() != ".pdf":
        return None
    if upload.stream.read(5) != b"%PDF-":
        return None
    upload.stream.seek(0)

    EMPLOYEE_REQUEST_DOCUMENT_DIRECTORY.mkdir(parents=True, exist_ok=True)
    stored_path = (
        EMPLOYEE_REQUEST_DOCUMENT_DIRECTORY / f"{uuid.uuid4().hex}.pdf"
    ).resolve()
    if stored_path.parent != EMPLOYEE_REQUEST_DOCUMENT_DIRECTORY:
        raise ValueError("La ruta del documento no es válida.")
    upload.save(stored_path)
    if stored_path.stat().st_size > MAX_SUPPORT_BYTES:
        stored_path.unlink()
        return None
    return upload.filename[:255], str(stored_path)

def create_initial_admin() -> None:
    cedula = input("Cédula del administrador: ").strip()
    nombre = input("Nombre del administrador: ").strip()
    email = input("Correo corporativo del administrador: ").strip().lower()
    if not CEDULA_PATTERN.fullmatch(cedula):
        raise SystemExit("La cédula debe contener entre 4 y 20 dígitos.")
    if not nombre or len(nombre) > 120:
        raise SystemExit("Ingrese un nombre válido (máximo 120 caracteres).")
    if not EMAIL_PATTERN.fullmatch(email):
        raise SystemExit("Ingrese un correo corporativo válido.")

    password = getpass("Contraseña temporal (mínimo 6 caracteres): ")
    confirmation = getpass("Confirme la contraseña: ")
    if len(password) < 6:
        raise SystemExit(
            "La contraseña temporal debe tener al menos 6 caracteres."
        )
    if password != confirmation:
        raise SystemExit("Las contraseñas no coinciden.")

    try:
        create_user(
            cedula,
            nombre,
            "admin",
            generate_password_hash(password),
            must_change_password=True,
            email=email,
        )
    except IntegrityError as error:
        raise SystemExit(
            "Ya existe una cuenta con esa cédula o correo."
        ) from error
    print("Cuenta administradora creada.")


def configure_internal_login() -> None:
    cedula = input("Cédula de la cuenta interna: ").strip()
    user = get_user_by_cedula(cedula)
    if user is None:
        raise SystemExit("No existe una cuenta con esa cédula.")
    if not INTERNAL_LOGIN_MODULES.intersection(get_user_modules(user["id"])):
        raise SystemExit("La cuenta no tiene acceso a módulos internos.")

    email = input("Correo corporativo: ").strip().lower()
    if len(email) > 254 or not EMAIL_PATTERN.fullmatch(email):
        raise SystemExit("Ingrese un correo corporativo válido.")
    password = getpass("Contraseña temporal (mínimo 6 caracteres): ")
    confirmation = getpass("Confirme la contraseña: ")
    if len(password) < 6 or len(password) > 128:
        raise SystemExit("La contraseña temporal debe tener entre 6 y 128 caracteres.")
    if password != confirmation:
        raise SystemExit("Las contraseñas no coinciden.")
    try:
        update_user_email(user["id"], email)
    except IntegrityError as error:
        raise SystemExit("Ese correo ya está asignado a otra cuenta.") from error
    update_user_password(
        user["id"],
        generate_password_hash(password),
        must_change_password=True,
    )
    print("Acceso interno actualizado. Se solicitará cambiar la contraseña al ingresar.")


def promote_existing_admin() -> None:
    cedula = input("Cédula de la cuenta que será administradora: ").strip()
    if not CEDULA_PATTERN.fullmatch(cedula):
        raise SystemExit("La cédula debe contener entre 4 y 20 dígitos.")
    user = get_user_by_cedula(cedula)
    if user is None:
        raise SystemExit("No existe una cuenta con esa cédula.")
    if not user["active"]:
        raise SystemExit("La cuenta está inactiva. No se modificó.")

    email = input("Correo corporativo del administrador: ").strip().lower()
    if len(email) > 254 or not EMAIL_PATTERN.fullmatch(email):
        raise SystemExit("Ingrese un correo corporativo válido.")
    password = getpass("Contraseña temporal (mínimo 6 caracteres): ")
    confirmation = getpass("Confirme la contraseña: ")
    if len(password) < 6 or len(password) > 128:
        raise SystemExit("La contraseña temporal debe tener entre 6 y 128 caracteres.")
    if password != confirmation:
        raise SystemExit("Las contraseñas no coinciden.")

    modules = set(get_user_modules(user["id"]))
    modules.add("admin")
    try:
        with connection_scope() as connection:
            connection.execute(
                """
                UPDATE users
                SET role = 'admin', email = ?, password_hash = ?,
                    must_change_password = 1
                WHERE id = ?
                """,
                (email, generate_password_hash(password), user["id"]),
            )
            connection.execute(
                "DELETE FROM user_module_permissions WHERE user_id = ?",
                (user["id"],),
            )
            connection.executemany(
                """
                INSERT INTO user_module_permissions (user_id, module)
                VALUES (?, ?)
                """,
                [(user["id"], module) for module in sorted(modules)],
            )
    except IntegrityError as error:
        raise SystemExit(
            "Ese correo ya está asignado a otra cuenta. No se modificó el usuario."
        ) from error
    print(
        "Cuenta actualizada como administradora. Se solicitará cambiar la contraseña al ingresar."
    )


def main() -> None:
    parser = argparse.ArgumentParser(description="Portal interno de Talento Humano")
    parser.add_argument(
        "command",
        nargs="?",
        choices=[
            "crear-admin",
            "configurar-acceso-interno",
            "promover-admin-existente",
        ],
        help="Crear o configurar una cuenta administradora",
    )
    args = parser.parse_args()
    if args.command == "crear-admin":
        create_initial_admin()
        return
    if args.command == "configurar-acceso-interno":
        configure_internal_login()
        return
    if args.command == "promover-admin-existente":
        promote_existing_admin()
        return

    port = int(os.environ.get("PORTAL_PORT", "8510"))
    host = os.environ.get("PORTAL_HOST", "0.0.0.0")
    serve(app, host=host, port=port)


from . import routes
