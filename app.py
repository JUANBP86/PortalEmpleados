import argparse
import csv
import hmac
import io
import logging
import os
import re
import secrets
import sqlite3
import uuid
from datetime import date, datetime, time, timedelta, timezone
from functools import wraps
from getpass import getpass
from pathlib import Path
from urllib.parse import urlparse

from dotenv import load_dotenv
from flask import (
    Flask,
    abort,
    flash,
    g,
    make_response,
    redirect,
    render_template,
    request,
    send_file,
    session,
    url_for,
)
from werkzeug.exceptions import RequestEntityTooLarge
from werkzeug.security import check_password_hash, generate_password_hash
from waitress import serve

from portal_db import (
    clear_login_attempts,
    count_recent_failed_attempts,
    connection_scope,
    create_employee_service_request,
    create_incapacity_request,
    create_user,
    create_permission_request,
    fetch_employee_service_requests,
    fetch_incapacity_requests,
    get_user_by_cedula,
    get_user_by_id,
    init_db,
    record_failed_login,
    update_user_password,
)


load_dotenv()
logging.basicConfig(level=logging.INFO)

app = Flask(__name__)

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

secret_key = os.environ.get("PORTAL_SECRET_KEY")
if not secret_key or len(secret_key) < 32:
    raise RuntimeError(
        "Defina PORTAL_SECRET_KEY con al menos 32 caracteres en el archivo .env."
    )
app.secret_key = secret_key
app.config.update(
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
PERMISSION_REASONS = (
    "Cita médica",
    "Personal",
    "Calamidad doméstica",
    "Otro",
)
SUPPORT_DIRECTORY = Path(
    os.environ.get(
        "PORTAL_SUPPORTS_DIR",
        Path(__file__).resolve().parent / "instance" / "soportes_permisos",
    )
).resolve()
INCAPACITY_SUPPORT_DIRECTORY = Path(
    os.environ.get(
        "PORTAL_INCAPACITY_SUPPORTS_DIR",
        Path(__file__).resolve().parent
        / "instance"
        / "soportes_incapacidades",
    )
).resolve()
EMPLOYEE_REQUEST_DOCUMENT_DIRECTORY = Path(
    os.environ.get(
        "PORTAL_EMPLOYEE_REQUEST_DOCUMENTS_DIR",
        Path(__file__).resolve().parent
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
    session.setdefault("csrf_token", secrets.token_urlsafe(32))
    user_id = session.get("user_id")
    g.user = get_user_by_id(user_id) if isinstance(user_id, int) else None
    if user_id is not None and (g.user is None or not g.user["active"]):
        session.clear()
        g.user = None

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
        if g.user["role"] != "admin":
            abort(403)
        return function(*args, **kwargs)

    return wrapped


def role_required(*roles):
    def decorate(function):
        @wraps(function)
        def wrapped(*args, **kwargs):
            if g.user["role"] not in roles:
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
                   processor.nombre AS processor_name
            FROM permission_requests pr
            JOIN users employee ON employee.id = pr.employee_id
            LEFT JOIN users reviewer ON reviewer.id = pr.hr_reviewer_id
            LEFT JOIN users processor ON processor.id = pr.payroll_processor_id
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
            "(employee.nombre LIKE ? OR employee.cedula LIKE ?)"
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


@app.get("/")
def home():
    if g.user is None:
        return redirect(url_for("login"))

    if g.user["role"] == "employee":
        role_title = "Empleado"
        modules = [
            {
                "name": "Solicitar un permiso",
                "description": "Registra una solicitud y consulta su estado.",
                "action": "Ir a permisos",
                "url": url_for("employee_permissions"),
                "available": True,
            },
            {
                "name": "Reportar una incapacidad",
                "description": "Envía las fechas y adjunta el certificado médico.",
                "action": "Ir a incapacidades",
                "url": url_for("employee_incapacities"),
                "available": True,
            },
            {
                "name": "Pedir documentos laborales",
                "description": "Solicita una certificación laboral o desprendible de nómina.",
                "action": "Ir a documentos",
                "url": url_for("employee_service_requests"),
                "available": True,
            },
        ]
    elif g.user["role"] == "admin":
        role_title = "Administrador"
        modules = [
            {
                "name": "Control de salidas",
                "description": "Abre el registro de salidas y regresos.",
                "action": "Abrir control",
                "url": valid_module_url(os.environ.get("SALIDAS_URL", "")),
                "available": True,
            },
            {
                "name": "Capacitación",
                "description": "Abre el portal de capacitación.",
                "action": "Abrir capacitación",
                "url": valid_module_url(os.environ.get("CAPACITACION_URL", "")),
                "available": True,
            },
            {
                "name": "Reportes de Talento Humano",
                "description": "Consulta y exporta los registros del portal.",
                "action": "Ver reportes",
                "url": url_for("hr_reports"),
                "available": True,
            },
            {
                "name": "Administrar usuarios",
                "description": "Crea cuentas y activa o desactiva usuarios.",
                "action": "Gestionar usuarios",
                "url": url_for("manage_users"),
                "available": True,
            },
        ]
    elif g.user["role"] == "th":
        role_title = "Talento Humano"
        with connection_scope() as connection:
            pending_permisos = connection.execute(
                "SELECT COUNT(*) FROM permission_requests WHERE status = 'pending'"
            ).fetchone()[0]
            pending_incapacidades = connection.execute(
                "SELECT COUNT(*) FROM incapacity_requests WHERE status = 'pending'"
            ).fetchone()[0]
            pending_solicitudes = connection.execute(
                "SELECT COUNT(*) FROM employee_service_requests WHERE status = 'pending' AND request_type = 'labor_certificate'"
            ).fetchone()[0]
        modules = [
            {
                "name": "Revisar permisos",
                "description": "Aprueba o rechaza solicitudes y registra la decisión de descuento.",
                "action": "Ver solicitudes",
                "url": url_for("hr_permissions"),
                "available": True,
                "pending": pending_permisos,
            },
            {
                "name": "Revisar incapacidades",
                "description": "Revisa certificados y envía los casos aprobados a Nómina.",
                "action": "Ver incapacidades",
                "url": url_for("hr_incapacities"),
                "available": True,
                "pending": pending_incapacidades,
            },
            {
                "name": "Entregar certificaciones laborales",
                "description": "Atiende solicitudes y entrega el documento al empleado.",
                "action": "Ver solicitudes",
                "url": url_for("hr_employee_service_requests"),
                "available": True,
                "pending": pending_solicitudes,
            },
            {
                "name": "Reportes de Talento Humano",
                "description": "Consulta y exporta los registros del portal.",
                "action": "Ver reportes",
                "url": url_for("hr_reports"),
                "available": True,
                "pending": 0,
            },
        ]
    else:
        role_title = "Nómina"
        with connection_scope() as connection:
            pending_permisos = connection.execute(
                "SELECT COUNT(*) FROM permission_requests WHERE status = 'payroll_pending'"
            ).fetchone()[0]
            pending_incapacidades = connection.execute(
                "SELECT COUNT(*) FROM incapacity_requests WHERE status = 'payroll_pending'"
            ).fetchone()[0]
            pending_desprendibles = connection.execute(
                "SELECT COUNT(*) FROM employee_service_requests WHERE status = 'pending' AND request_type = 'payslip'"
            ).fetchone()[0]
        modules = [
            {
                "name": "Procesar permisos aprobados",
                "description": "Consulta las decisiones de TH y registra el procesamiento.",
                "action": "Ver permisos",
                "url": url_for("payroll_permissions"),
                "available": True,
                "pending": pending_permisos,
            },
            {
                "name": "Procesar incapacidades",
                "description": "Consulta los casos aprobados y registra su trámite.",
                "action": "Ver incapacidades",
                "url": url_for("payroll_incapacities"),
                "available": True,
                "pending": pending_incapacidades,
            },
            {
                "name": "Entregar desprendibles",
                "description": "Atiende solicitudes y entrega el PDF al empleado.",
                "action": "Ver solicitudes",
                "url": url_for("payroll_employee_service_requests"),
                "available": True,
                "pending": pending_desprendibles,
            },
        ]
    return render_template(
        "dashboard.html", modules=modules, role_title=role_title
    )


@app.get("/th/reportes")
@login_required
@role_required("admin", "th")
def hr_reports():
    date_from = request.args.get("desde", "").strip()
    date_to = request.args.get("hasta", "").strip()
    request_type = request.args.get("tipo", "todos")
    status = request.args.get("estado", "todos")
    allowed_types = {"todos", "permisos", "incapacidades"}
    allowed_statuses = {
        "todos",
        "pending",
        "payroll_pending",
        "rejected",
        "completed",
    }

    if request_type not in allowed_types or status not in allowed_statuses:
        abort(400, description="Los filtros del reporte no son válidos.")
    try:
        if date_from:
            date.fromisoformat(date_from)
        if date_to:
            date.fromisoformat(date_to)
    except ValueError:
        abort(400, description="Ingrese fechas válidas para el reporte.")
    if date_from and date_to and date_from > date_to:
        abort(400, description="La fecha inicial no puede ser posterior a la final.")

    permission_conditions = []
    permission_parameters = []
    if date_from:
        permission_conditions.append("pr.requested_date >= ?")
        permission_parameters.append(date_from)
    if date_to:
        permission_conditions.append("pr.requested_date <= ?")
        permission_parameters.append(date_to)
    if status != "todos":
        permission_conditions.append("pr.status = ?")
        permission_parameters.append(status)
    permission_where = (
        "WHERE " + " AND ".join(permission_conditions)
        if permission_conditions
        else ""
    )

    incapacity_conditions = []
    incapacity_parameters = []
    if date_from:
        incapacity_conditions.append("ir.end_date >= ?")
        incapacity_parameters.append(date_from)
    if date_to:
        incapacity_conditions.append("ir.start_date <= ?")
        incapacity_parameters.append(date_to)
    if status != "todos":
        incapacity_conditions.append("ir.status = ?")
        incapacity_parameters.append(status)
    incapacity_where = (
        "WHERE " + " AND ".join(incapacity_conditions)
        if incapacity_conditions
        else ""
    )

    permission_rows = []
    incapacity_rows = []
    with connection_scope() as connection:
        if request_type in {"todos", "permisos"}:
            permission_rows = connection.execute(
                f"""
                SELECT pr.id, employee.nombre AS employee_name,
                       employee.cedula AS employee_cedula,
                       employee.area AS employee_area,
                       pr.requested_date AS start_date,
                       pr.requested_date AS end_date,
                       pr.start_time, pr.end_time, pr.duration_hours,
                       pr.reason_type, pr.status, pr.payroll_discount,
                       reviewer.nombre AS reviewer_name,
                       processor.nombre AS processor_name,
                       pr.created_at
                FROM permission_requests pr
                JOIN users employee ON employee.id = pr.employee_id
                LEFT JOIN users reviewer ON reviewer.id = pr.hr_reviewer_id
                LEFT JOIN users processor ON processor.id = pr.payroll_processor_id
                {permission_where}
                ORDER BY pr.requested_date DESC, pr.id DESC
                """,
                permission_parameters,
            ).fetchall()
        if request_type in {"todos", "incapacidades"}:
            incapacity_rows = connection.execute(
                f"""
                SELECT ir.id, employee.nombre AS employee_name,
                       employee.cedula AS employee_cedula,
                       employee.area AS employee_area,
                       ir.start_date, ir.end_date, ir.duration_days,
                       ir.status, reviewer.nombre AS reviewer_name,
                       processor.nombre AS processor_name, ir.created_at
                FROM incapacity_requests ir
                JOIN users employee ON employee.id = ir.employee_id
                LEFT JOIN users reviewer ON reviewer.id = ir.hr_reviewer_id
                LEFT JOIN users processor ON processor.id = ir.payroll_processor_id
                {incapacity_where}
                ORDER BY ir.start_date DESC, ir.id DESC
                """,
                incapacity_parameters,
            ).fetchall()

    status_labels = {
        "pending": "Pendiente de TH",
        "payroll_pending": "Enviado a Nómina",
        "rejected": "Rechazado",
        "completed": "Procesado por Nómina",
    }
    if request.args.get("formato") == "csv":
        output = io.StringIO(newline="")
        writer = csv.writer(output)
        writer.writerow(
            [
                "Tipo",
                "Empleado",
                "Cédula",
                "Área",
                "Fecha inicial",
                "Fecha final",
                "Hora inicial",
                "Hora final",
                "Duración",
                "Unidad",
                "Motivo",
                "Estado",
                "Descontable",
                "Revisó TH",
                "Procesó Nómina",
                "Creado",
            ]
        )
        for item in permission_rows:
            writer.writerow(
                [
                    "Permiso",
                    item["employee_name"],
                    item["employee_cedula"],
                    item["employee_area"],
                    item["start_date"],
                    item["end_date"],
                    item["start_time"],
                    item["end_time"],
                    item["duration_hours"],
                    "horas",
                    item["reason_type"],
                    status_labels[item["status"]],
                    (
                        "Sí"
                        if item["payroll_discount"] == 1
                        else "No" if item["payroll_discount"] == 0 else "Pendiente"
                    ),
                    item["reviewer_name"],
                    item["processor_name"],
                    item["created_at"],
                ]
            )
        for item in incapacity_rows:
            writer.writerow(
                [
                    "Incapacidad",
                    item["employee_name"],
                    item["employee_cedula"],
                    item["employee_area"],
                    item["start_date"],
                    item["end_date"],
                    "",
                    "",
                    item["duration_days"],
                    "días calendario",
                    "",
                    status_labels[item["status"]],
                    "",
                    item["reviewer_name"],
                    item["processor_name"],
                    item["created_at"],
                ]
            )

        def safe_csv_value(value):
            text = "" if value is None else str(value)
            if text.lstrip(" \t\r\n").startswith(("=", "+", "-", "@")):
                return "'" + text
            return text

        output.seek(0)
        rows = list(csv.reader(output))
        safe_output = io.StringIO(newline="")
        csv.writer(safe_output).writerows(
            [[safe_csv_value(value) for value in row] for row in rows]
        )
        response = make_response("\ufeff" + safe_output.getvalue())
        response.headers["Content-Type"] = "text/csv; charset=utf-8"
        response.headers["Content-Disposition"] = (
            'attachment; filename="reporte-talento-humano.csv"'
        )
        response.headers["Cache-Control"] = "private, no-store"
        return response

    return render_template(
        "reportes.html",
        permission_requests=permission_rows,
        incapacity_requests=incapacity_rows,
        date_from=date_from,
        date_to=date_to,
        request_type=request_type,
        selected_status=status,
        status_labels=status_labels,
    )


@app.get("/health")
def health():
    return {"status": "ok"}


@app.route("/login", methods=["GET", "POST"])
def login():
    if g.user is not None:
        return redirect(url_for("home"))

    if request.method == "POST":
        cedula = request.form.get("cedula", "").strip()
        password = request.form.get("password", "")
        remote_addr = request.remote_addr or "unknown"
        generic_error = (
            "No fue posible iniciar sesión. Verifique sus datos o espere unos minutos."
        )

        if (
            not CEDULA_PATTERN.fullmatch(cedula)
            or not password
            or len(password) > 128
        ):
            flash(generic_error, "error")
            return render_template("login.html"), 401

        cutoff = (
            datetime.now(timezone.utc) - timedelta(minutes=LOCKOUT_MINUTES)
        ).strftime("%Y-%m-%d %H:%M:%S")
        attempts = count_recent_failed_attempts(cedula, remote_addr, cutoff)
        user = get_user_by_cedula(cedula)
        password_matches = check_password_hash(
            user["password_hash"] if user else DUMMY_PASSWORD_HASH, password
        )

        if (
            attempts >= MAX_LOGIN_ATTEMPTS
            or user is None
            or not user["active"]
            or not password_matches
        ):
            record_failed_login(cedula, remote_addr)
            flash(generic_error, "error")
            return render_template("login.html"), 401

        clear_login_attempts(cedula)
        session.clear()
        session["user_id"] = user["id"]
        session["csrf_token"] = secrets.token_urlsafe(32)
        session.permanent = True
        destination = (
            "change_password" if user["must_change_password"] else "home"
        )
        return redirect(url_for(destination))

    return render_template("login.html")


@app.route("/cuenta/contrasena", methods=["GET", "POST"])
@login_required
def change_password():
    if request.method == "POST":
        current_password = request.form.get("current_password", "")
        new_password = request.form.get("new_password", "")
        confirmation = request.form.get("confirm_password", "")

        if not check_password_hash(g.user["password_hash"], current_password):
            flash("La contraseña actual no es correcta.", "error")
            return render_template("change_password.html"), 400
        if len(new_password) < 12:
            flash("La nueva contraseña debe tener al menos 12 caracteres.", "error")
            return render_template("change_password.html"), 400
        if len(new_password) > 128:
            flash("La nueva contraseña no puede superar 128 caracteres.", "error")
            return render_template("change_password.html"), 400
        if new_password != confirmation:
            flash("Las contraseñas nuevas no coinciden.", "error")
            return render_template("change_password.html"), 400
        if check_password_hash(g.user["password_hash"], new_password):
            flash("La nueva contraseña debe ser diferente a la actual.", "error")
            return render_template("change_password.html"), 400

        update_user_password(
            g.user["id"], generate_password_hash(new_password)
        )
        flash("Contraseña actualizada correctamente.", "success")
        return redirect(url_for("home"))

    return render_template("change_password.html")


@app.post("/logout")
@login_required
def logout():
    session.clear()
    flash("Sesión cerrada.", "success")
    return redirect(url_for("login"))


@app.get("/admin/usuarios")
@admin_required
def manage_users():
    with connection_scope() as connection:
        users = connection.execute(
            """
            SELECT id, cedula, nombre, role, area, active, created_at
            FROM users
            ORDER BY nombre COLLATE NOCASE
            """
        ).fetchall()
    return render_template("users.html", users=users)


@app.post("/admin/usuarios")
@admin_required
def add_employee():
    cedula = request.form.get("cedula", "").strip()
    nombre = request.form.get("nombre", "").strip()
    area = request.form.get("area", "").strip()
    role = request.form.get("role", "employee")
    if not CEDULA_PATTERN.fullmatch(cedula):
        flash("La cédula debe contener entre 4 y 20 dígitos.", "error")
        return redirect(url_for("manage_users"))
    if not nombre or len(nombre) > 120:
        flash("Ingrese un nombre válido (máximo 120 caracteres).", "error")
        return redirect(url_for("manage_users"))
    if not area or len(area) > 100:
        flash("Ingrese el área o proceso (máximo 100 caracteres).", "error")
        return redirect(url_for("manage_users"))
    if role not in {"admin", "th", "employee", "payroll"}:
        flash("Seleccione un tipo de cuenta válido.", "error")
        return redirect(url_for("manage_users"))

    initial_password = cedula[-4:]
    try:
        create_user(
            cedula,
            nombre,
            role,
            generate_password_hash(initial_password),
            area,
            must_change_password=True,
        )
    except sqlite3.IntegrityError:
        flash("Ya existe una cuenta con esa cédula.", "error")
        return redirect(url_for("manage_users"))

    role_names = {
        "admin": "administrador",
        "th": "Talento Humano",
        "employee": "empleado",
        "payroll": "Nómina",
    }
    flash(f"Cuenta de {role_names[role]} creada.", "success")
    return redirect(url_for("manage_users"))


@app.post("/admin/usuarios/<int:user_id>/desactivar")
@admin_required
def deactivate_user(user_id: int):
    if user_id == g.user["id"]:
        flash("No puede desactivar su propia cuenta.", "error")
        return redirect(url_for("manage_users"))

    with connection_scope() as connection:
        user = connection.execute(
            "SELECT id, role, active FROM users WHERE id = ?", (user_id,)
        ).fetchone()
        if user is None:
            abort(404)
        if user["role"] == "admin" and user["active"]:
            active_admins = connection.execute(
                """
                SELECT COUNT(*) FROM users
                WHERE role = 'admin' AND active = 1
                """
            ).fetchone()[0]
            if active_admins <= 1:
                flash(
                    "Debe quedar al menos una cuenta administradora activa.",
                    "error",
                )
                return redirect(url_for("manage_users"))
        connection.execute(
            "UPDATE users SET active = 0 WHERE id = ?", (user_id,)
        )

    flash("Cuenta desactivada.", "success")
    return redirect(url_for("manage_users"))


@app.post("/admin/usuarios/<int:user_id>/activar")
@admin_required
def activate_user(user_id: int):
    with connection_scope() as connection:
        cursor = connection.execute(
            """
            UPDATE users SET active = 1
            WHERE id = ? AND active = 0
            """,
            (user_id,),
        )
        if cursor.rowcount != 1:
            exists = connection.execute(
                "SELECT 1 FROM users WHERE id = ?", (user_id,)
            ).fetchone()
            if exists is None:
                abort(404)
            flash("La cuenta ya está activa.", "success")
            return redirect(url_for("manage_users"))

    flash("Cuenta reactivada.", "success")
    return redirect(url_for("manage_users"))


@app.route("/permisos", methods=["GET", "POST"])
@login_required
@role_required("employee")
def employee_permissions():
    if request.method == "POST":
        requested_date = request.form.get("requested_date", "")
        start_value = request.form.get("start_time", "")
        end_value = request.form.get("end_time", "")
        reason_type = request.form.get("reason_type", "")
        reason_detail = request.form.get("reason_detail", "").strip()
        employee_confirmation = request.form.get("employee_confirmation")
        upload = request.files.get("support")

        try:
            permission_date = date.fromisoformat(requested_date)
            start_time = time.fromisoformat(start_value)
            end_time = time.fromisoformat(end_value)
        except ValueError:
            flash("Ingrese una fecha y un rango de horas válidos.", "error")
            return redirect(url_for("employee_permissions"))

        if end_time <= start_time:
            flash("La hora final debe ser posterior a la hora inicial.", "error")
            return redirect(url_for("employee_permissions"))
        if reason_type not in PERMISSION_REASONS:
            flash("Seleccione un motivo válido.", "error")
            return redirect(url_for("employee_permissions"))
        if not reason_detail or len(reason_detail) > 2000:
            flash("Describa el motivo (máximo 2000 caracteres).", "error")
            return redirect(url_for("employee_permissions"))
        if employee_confirmation != "yes":
            flash("Confirme la solicitud antes de enviarla.", "error")
            return redirect(url_for("employee_permissions"))
        if reason_type == "Cita médica" and (upload is None or not upload.filename):
            flash("Adjunte la constancia o certificado médico.", "error")
            return redirect(url_for("employee_permissions"))

        saved_support = None
        if upload is not None and upload.filename:
            saved_support = valid_support_file(upload)
            if saved_support is None:
                flash(
                    "El soporte debe ser un PDF, JPG o PNG válido y no superar 9 MB.",
                    "error",
                )
                return redirect(url_for("employee_permissions"))

        start_minutes = start_time.hour * 60 + start_time.minute
        end_minutes = end_time.hour * 60 + end_time.minute
        support_name, support_path = saved_support or (None, None)
        try:
            create_permission_request(
                g.user["id"],
                permission_date.isoformat(),
                start_time.strftime("%H:%M"),
                end_time.strftime("%H:%M"),
                (end_minutes - start_minutes) / 60,
                reason_type,
                reason_detail,
                support_name,
                support_path,
            )
        except sqlite3.Error:
            if support_path:
                Path(support_path).unlink(missing_ok=True)
            app.logger.exception("Error registrando solicitud de permiso")
            flash("No fue posible registrar la solicitud. Intente de nuevo.", "error")
            return redirect(url_for("employee_permissions"))

        flash("Solicitud enviada a Talento Humano para revisión.", "success")
        return redirect(url_for("employee_permissions"))

    requests_for_employee = fetch_permission_requests(
        "WHERE pr.employee_id = ?", (g.user["id"],)
    )
    return render_template(
        "permisos_employee.html",
        permission_requests=requests_for_employee,
        reasons=PERMISSION_REASONS,
    )


@app.route("/incapacidades", methods=["GET", "POST"])
@login_required
@role_required("employee")
def employee_incapacities():
    if request.method == "POST":
        start_value = request.form.get("start_date", "")
        end_value = request.form.get("end_date", "")
        health_provider = request.form.get("health_provider", "").strip()
        observations = request.form.get("observations", "").strip()
        employee_confirmation = request.form.get("employee_confirmation")
        upload = request.files.get("support")

        try:
            start_date = date.fromisoformat(start_value)
            end_date = date.fromisoformat(end_value)
        except ValueError:
            flash("Ingrese las fechas de inicio y fin de la incapacidad.", "error")
            return redirect(url_for("employee_incapacities"))

        if end_date < start_date:
            flash("La fecha final no puede ser anterior a la fecha inicial.", "error")
            return redirect(url_for("employee_incapacities"))
        if len(health_provider) > 120 or len(observations) > 1000:
            flash("Revise la longitud de los campos ingresados.", "error")
            return redirect(url_for("employee_incapacities"))
        if employee_confirmation != "yes":
            flash("Confirme la información antes de enviar la incapacidad.", "error")
            return redirect(url_for("employee_incapacities"))
        if upload is None or not upload.filename:
            flash("Adjunte el certificado de incapacidad médica.", "error")
            return redirect(url_for("employee_incapacities"))

        saved_support = valid_support_file(
            upload, INCAPACITY_SUPPORT_DIRECTORY
        )
        if saved_support is None:
            flash(
                "El certificado debe ser un PDF, JPG o PNG válido y no superar 9 MB.",
                "error",
            )
            return redirect(url_for("employee_incapacities"))

        support_name, support_path = saved_support
        duration_days = (end_date - start_date).days + 1
        try:
            create_incapacity_request(
                g.user["id"],
                start_date.isoformat(),
                end_date.isoformat(),
                duration_days,
                health_provider,
                observations,
                support_name,
                support_path,
            )
        except sqlite3.Error:
            Path(support_path).unlink(missing_ok=True)
            app.logger.exception("Error registrando solicitud de incapacidad")
            flash(
                "No fue posible registrar la incapacidad. Intente de nuevo.",
                "error",
            )
            return redirect(url_for("employee_incapacities"))

        flash("Incapacidad enviada a Talento Humano para revisión.", "success")
        return redirect(url_for("employee_incapacities"))

    requests_for_employee = fetch_incapacity_requests(
        "WHERE ir.employee_id = ?", (g.user["id"],)
    )
    return render_template(
        "incapacidades_employee.html",
        incapacity_requests=requests_for_employee,
    )


@app.route("/solicitudes", methods=["GET", "POST"])
@login_required
@role_required("employee")
def employee_service_requests():
    if request.method == "POST":
        request_type = request.form.get("request_type", "")
        purpose = request.form.get("purpose", "").strip()
        confirmation = request.form.get("employee_confirmation")
        payroll_month = None
        payroll_year = None

        if request_type not in {"labor_certificate", "payslip"}:
            abort(400, description="Seleccione un tipo de solicitud válido.")
        if confirmation != "yes":
            flash("Confirme la solicitud antes de enviarla.", "error")
            return redirect(url_for("employee_service_requests"))
        if len(purpose) > 1000:
            flash("El detalle no puede superar 1000 caracteres.", "error")
            return redirect(url_for("employee_service_requests"))
        if request_type == "payslip":
            try:
                payroll_month = int(request.form.get("payroll_month", ""))
                payroll_year = int(request.form.get("payroll_year", ""))
            except ValueError:
                flash("Seleccione el mes y año del desprendible.", "error")
                return redirect(url_for("employee_service_requests"))
            if not 1 <= payroll_month <= 12 or not 2000 <= payroll_year <= date.today().year:
                flash("El período del desprendible no es válido.", "error")
                return redirect(url_for("employee_service_requests"))
            purpose = ""
        else:
            payroll_month = None
            payroll_year = None

        try:
            create_employee_service_request(
                g.user["id"],
                request_type,
                purpose,
                payroll_month,
                payroll_year,
            )
        except sqlite3.Error:
            app.logger.exception("Error registrando solicitud laboral")
            flash("No fue posible registrar la solicitud. Intente de nuevo.", "error")
            return redirect(url_for("employee_service_requests"))

        flash("Solicitud enviada al área responsable.", "success")
        return redirect(url_for("employee_service_requests"))

    requests_for_employee = fetch_employee_service_requests(
        "WHERE sr.employee_id = ?", (g.user["id"],)
    )
    return render_template(
        "solicitudes_employee.html",
        service_requests=requests_for_employee,
        months=(
            "Enero", "Febrero", "Marzo", "Abril", "Mayo", "Junio",
            "Julio", "Agosto", "Septiembre", "Octubre", "Noviembre",
            "Diciembre",
        ),
        current_year=date.today().year,
    )


@app.get("/th/solicitudes")
@login_required
@role_required("th")
def hr_employee_service_requests():
    statuses = ("todos", "pending", "completed")
    filters = parse_queue_filters(statuses)
    conditions, parameters = build_queue_conditions(
        filters,
        "sr.status",
        "date(sr.created_at)",
    )
    conditions.insert(0, "sr.request_type = ?")
    service_requests = fetch_employee_service_requests(
        "WHERE " + " AND ".join(conditions),
        ("labor_certificate",) + parameters,
    )
    return render_template(
        "solicitudes_queue.html",
        service_requests=service_requests,
        queue_filters=filters,
        queue_statuses=queue_status_options(statuses),
        filtered_count=len(service_requests),
        request_type="labor_certificate",
        page_title="Certificaciones laborales",
        page_description="Revise las solicitudes y entregue la certificación laboral en PDF.",
        request_type_label="Certificación laboral",
        submit_label="Entregar certificación",
    )


@app.get("/nomina/desprendibles")
@login_required
@role_required("payroll")
def payroll_employee_service_requests():
    statuses = ("pending", "completed")
    filters = parse_queue_filters(statuses, default_status="pending")
    conditions, parameters = build_queue_conditions(
        filters,
        "sr.status",
        "date(sr.created_at)",
    )
    conditions.insert(0, "sr.request_type = ?")
    service_requests = fetch_employee_service_requests(
        "WHERE " + " AND ".join(conditions),
        ("payslip",) + parameters,
    )
    return render_template(
        "solicitudes_queue.html",
        service_requests=service_requests,
        queue_filters=filters,
        queue_statuses=queue_status_options(statuses),
        filtered_count=len(service_requests),
        request_type="payslip",
        page_title="Desprendibles de nómina",
        page_description="Revise las solicitudes y entregue el desprendible en PDF.",
        request_type_label="Desprendible de nómina",
        submit_label="Entregar desprendible",
    )


@app.post("/solicitudes/<int:request_id>/atender")
@login_required
@role_required("th", "payroll")
def process_employee_service_request(request_id: int):
    request_type = (
        "labor_certificate" if g.user["role"] == "th" else "payslip"
    )
    destination = (
        "hr_employee_service_requests"
        if request_type == "labor_certificate"
        else "payroll_employee_service_requests"
    )
    with connection_scope() as connection:
        service_request = connection.execute(
            """
            SELECT request_type, status
            FROM employee_service_requests
            WHERE id = ?
            """,
            (request_id,),
        ).fetchone()
    if service_request is None or service_request["request_type"] != request_type:
        abort(404)
    if service_request["status"] != "pending":
        flash("La solicitud ya fue atendida.", "error")
        return redirect(url_for(destination))

    note = request.form.get("note", "").strip()
    if len(note) > 1000:
        flash("La observación no puede superar 1000 caracteres.", "error")
        return redirect(url_for(destination))
    saved_document = save_pdf_document(request.files.get("document"))
    if saved_document is None:
        flash("Adjunte un documento PDF válido de máximo 9 MB.", "error")
        return redirect(url_for(destination))

    document_name, document_path = saved_document
    try:
        with connection_scope() as connection:
            cursor = connection.execute(
                """
                UPDATE employee_service_requests
                SET status = 'completed', processor_id = ?, processed_at = ?,
                    processor_note = ?, document_name = ?, document_path = ?
                WHERE id = ? AND request_type = ? AND status = 'pending'
                """,
                (
                    g.user["id"],
                    datetime.now().astimezone().isoformat(timespec="seconds"),
                    note or None,
                    document_name,
                    document_path,
                    request_id,
                    request_type,
                ),
            )
            if cursor.rowcount != 1:
                Path(document_path).unlink(missing_ok=True)
                flash("La solicitud ya fue atendida o no existe.", "error")
                return redirect(url_for(destination))
    except sqlite3.Error:
        Path(document_path).unlink(missing_ok=True)
        app.logger.exception("Error atendiendo solicitud laboral %s", request_id)
        flash("No fue posible entregar el documento. Intente de nuevo.", "error")
        return redirect(url_for(destination))

    flash("Documento entregado al empleado.", "success")
    return redirect(url_for(destination))


@app.get("/solicitudes/<int:request_id>/documento")
@login_required
def employee_service_request_document(request_id: int):
    with connection_scope() as connection:
        service_request = connection.execute(
            """
            SELECT employee_id, request_type, status, document_name, document_path
            FROM employee_service_requests
            WHERE id = ?
            """,
            (request_id,),
        ).fetchone()
    if service_request is None or service_request["status"] != "completed":
        abort(404)
    allowed_role = (
        "th" if service_request["request_type"] == "labor_certificate" else "payroll"
    )
    if g.user["role"] == "employee":
        if service_request["employee_id"] != g.user["id"]:
            abort(404)
    elif g.user["role"] != allowed_role:
        abort(404)

    document_path = Path(service_request["document_path"]).resolve()
    if (
        document_path.parent != EMPLOYEE_REQUEST_DOCUMENT_DIRECTORY
        or document_path.suffix.lower() != ".pdf"
        or not document_path.is_file()
    ):
        app.logger.error(
            "Documento no encontrado para solicitud laboral %s", request_id
        )
        abort(404)
    with document_path.open("rb") as document_file:
        if document_file.read(5) != b"%PDF-":
            app.logger.error(
                "Formato de documento inválido para solicitud laboral %s",
                request_id,
            )
            abort(404)
    response = send_file(
        document_path,
        as_attachment=True,
        download_name=Path(service_request["document_name"]).name,
        mimetype="application/pdf",
    )
    response.headers["Cache-Control"] = "private, no-store"
    response.headers["Pragma"] = "no-cache"
    return response


@app.get("/permisos/<int:request_id>/soporte")
@login_required
def permission_support(request_id: int):
    if g.user["role"] not in {"th", "employee"}:
        abort(403)
    with connection_scope() as connection:
        permission = connection.execute(
            """
            SELECT employee_id, support_name, support_path
            FROM permission_requests WHERE id = ?
            """,
            (request_id,),
        ).fetchone()
    if permission is None or not permission["support_path"]:
        abort(404)
    if g.user["role"] == "employee" and permission["employee_id"] != g.user["id"]:
        abort(404)

    support_path = Path(permission["support_path"]).resolve()
    if support_path.parent != SUPPORT_DIRECTORY or not support_path.is_file():
        app.logger.error("Soporte de permiso no encontrado para solicitud %s", request_id)
        abort(404)
    return send_file(
        support_path,
        as_attachment=True,
        download_name=permission["support_name"],
        mimetype="application/octet-stream",
    )


@app.get("/incapacidades/<int:request_id>/soporte")
@login_required
def incapacity_support(request_id: int):
    if g.user["role"] not in {"th", "employee", "payroll"}:
        abort(403)
    with connection_scope() as connection:
        incapacity = connection.execute(
            """
            SELECT employee_id, support_name, support_path, status
            FROM incapacity_requests WHERE id = ?
            """,
            (request_id,),
        ).fetchone()
    if incapacity is None:
        abort(404)
    if (
        g.user["role"] == "payroll"
        and incapacity["status"] not in {"payroll_pending", "completed"}
    ):
        abort(404)
    if (
        g.user["role"] == "employee"
        and incapacity["employee_id"] != g.user["id"]
    ):
        abort(404)

    support_path = Path(incapacity["support_path"]).resolve()
    if (
        support_path.parent != INCAPACITY_SUPPORT_DIRECTORY
        or not support_path.is_file()
    ):
        app.logger.error(
            "Certificado de incapacidad no encontrado para solicitud %s",
            request_id,
        )
        abort(404)
    content_types = {
        ".pdf": "application/pdf",
        ".jpg": "image/jpeg",
        ".jpeg": "image/jpeg",
        ".png": "image/png",
    }
    mimetype = content_types.get(support_path.suffix.lower())
    if mimetype is None:
        app.logger.error(
            "Formato de certificado no permitido para incapacidad %s",
            request_id,
        )
        abort(404)
    response = send_file(
        support_path,
        as_attachment=False,
        download_name=incapacity["support_name"],
        mimetype=mimetype,
    )
    response.headers["Cache-Control"] = "private, no-store"
    response.headers["Pragma"] = "no-cache"
    return response


@app.get("/th/permisos")
@login_required
@role_required("th")
def hr_permissions():
    statuses = ("todos", "pending", "payroll_pending", "rejected", "completed")
    filters = parse_queue_filters(statuses)
    conditions, parameters = build_queue_conditions(
        filters,
        "pr.status",
        "pr.requested_date",
    )
    where_clause = "WHERE " + " AND ".join(conditions) if conditions else ""
    permission_requests = fetch_permission_requests(where_clause, parameters)
    return render_template(
        "permisos_hr.html",
        permission_requests=permission_requests,
        queue_filters=filters,
        queue_statuses=queue_status_options(statuses),
        filtered_count=len(permission_requests),
    )


@app.post("/th/permisos/<int:request_id>/decision")
@login_required
@role_required("th")
def review_permission(request_id: int):
    decision = request.form.get("decision", "")
    note = request.form.get("note", "").strip()
    discount_value = request.form.get("payroll_discount", "")
    if decision not in {"approve", "reject"} or len(note) > 1000:
        flash("La decisión o la observación no es válida.", "error")
        return redirect(url_for("hr_permissions"))
    if decision == "approve" and discount_value not in {"yes", "no"}:
        flash("Indique si el permiso genera descuento salarial.", "error")
        return redirect(url_for("hr_permissions"))

    new_status = "payroll_pending" if decision == "approve" else "rejected"
    payroll_discount = (
        1 if discount_value == "yes" else 0
    ) if decision == "approve" else None
    with connection_scope() as connection:
        cursor = connection.execute(
            """
            UPDATE permission_requests
            SET status = ?, payroll_discount = ?, hr_reviewer_id = ?,
                hr_reviewed_at = ?, hr_note = ?
            WHERE id = ? AND status = 'pending'
            """,
            (
                new_status,
                payroll_discount,
                g.user["id"],
                datetime.now().astimezone().isoformat(timespec="seconds"),
                note or None,
                request_id,
            ),
        )
        if cursor.rowcount != 1:
            flash("La solicitud ya fue procesada o no existe.", "error")
            return redirect(url_for("hr_permissions"))

    flash(
        "Permiso aprobado y enviado a Nómina."
        if decision == "approve"
        else "Permiso rechazado.",
        "success",
    )
    return redirect(url_for("hr_permissions"))


@app.get("/th/incapacidades")
@login_required
@role_required("th")
def hr_incapacities():
    statuses = ("todos", "pending", "payroll_pending", "rejected", "completed")
    filters = parse_queue_filters(statuses)
    conditions, parameters = build_queue_conditions(
        filters,
        "ir.status",
        "ir.start_date",
        "ir.end_date",
    )
    where_clause = "WHERE " + " AND ".join(conditions) if conditions else ""
    incapacity_requests = fetch_incapacity_requests(
        where_clause, parameters
    )
    return render_template(
        "incapacidades_hr.html",
        incapacity_requests=incapacity_requests,
        queue_filters=filters,
        queue_statuses=queue_status_options(statuses),
        filtered_count=len(incapacity_requests),
    )


@app.post("/th/incapacidades/<int:request_id>/decision")
@login_required
@role_required("th")
def review_incapacity(request_id: int):
    decision = request.form.get("decision", "")
    note = request.form.get("note", "").strip()
    if decision not in {"approve", "reject"} or len(note) > 1000:
        flash("La decisión o la observación no es válida.", "error")
        return redirect(url_for("hr_incapacities"))
    if decision == "reject" and not note:
        flash("Indique el motivo del rechazo.", "error")
        return redirect(url_for("hr_incapacities"))

    new_status = "payroll_pending" if decision == "approve" else "rejected"
    with connection_scope() as connection:
        cursor = connection.execute(
            """
            UPDATE incapacity_requests
            SET status = ?, hr_reviewer_id = ?, hr_reviewed_at = ?, hr_note = ?
            WHERE id = ? AND status = 'pending'
            """,
            (
                new_status,
                g.user["id"],
                datetime.now().astimezone().isoformat(timespec="seconds"),
                note or None,
                request_id,
            ),
        )
        if cursor.rowcount != 1:
            flash("La incapacidad ya fue procesada o no existe.", "error")
            return redirect(url_for("hr_incapacities"))

    flash(
        "Incapacidad aprobada y enviada a Nómina."
        if decision == "approve"
        else "Incapacidad rechazada.",
        "success",
    )
    return redirect(url_for("hr_incapacities"))


@app.get("/nomina/permisos")
@login_required
@role_required("payroll")
def payroll_permissions():
    statuses = ("payroll_pending", "completed")
    filters = parse_queue_filters(statuses, default_status="payroll_pending")
    conditions, parameters = build_queue_conditions(
        filters,
        "pr.status",
        "pr.requested_date",
    )
    where_clause = "WHERE " + " AND ".join(conditions)
    permission_requests = fetch_permission_requests(
        where_clause,
        parameters,
    )
    return render_template(
        "permisos_payroll.html",
        permission_requests=permission_requests,
        queue_filters=filters,
        queue_statuses=queue_status_options(statuses),
        filtered_count=len(permission_requests),
    )


@app.post("/nomina/permisos/<int:request_id>/procesar")
@login_required
@role_required("payroll")
def process_payroll_permission(request_id: int):
    note = request.form.get("note", "").strip()
    if len(note) > 1000:
        flash("La observación no puede superar 1000 caracteres.", "error")
        return redirect(url_for("payroll_permissions"))

    with connection_scope() as connection:
        cursor = connection.execute(
            """
            UPDATE permission_requests
            SET status = 'completed', payroll_processor_id = ?,
                payroll_processed_at = ?, payroll_note = ?
            WHERE id = ? AND status = 'payroll_pending'
            """,
            (
                g.user["id"],
                datetime.now().astimezone().isoformat(timespec="seconds"),
                note or None,
                request_id,
            ),
        )
        if cursor.rowcount != 1:
            flash("La solicitud ya fue procesada o no existe.", "error")
            return redirect(url_for("payroll_permissions"))

    flash("El permiso quedó registrado como procesado por Nómina.", "success")
    return redirect(url_for("payroll_permissions"))


@app.get("/nomina/incapacidades")
@login_required
@role_required("payroll")
def payroll_incapacities():
    statuses = ("payroll_pending", "completed")
    filters = parse_queue_filters(statuses, default_status="payroll_pending")
    conditions, parameters = build_queue_conditions(
        filters,
        "ir.status",
        "ir.start_date",
        "ir.end_date",
    )
    where_clause = "WHERE " + " AND ".join(conditions)
    incapacity_requests = fetch_incapacity_requests(
        where_clause,
        parameters,
        include_sensitive=False,
    )
    return render_template(
        "incapacidades_payroll.html",
        incapacity_requests=incapacity_requests,
        queue_filters=filters,
        queue_statuses=queue_status_options(statuses),
        filtered_count=len(incapacity_requests),
    )


@app.post("/nomina/incapacidades/<int:request_id>/procesar")
@login_required
@role_required("payroll")
def process_payroll_incapacity(request_id: int):
    note = request.form.get("note", "").strip()
    if len(note) > 1000:
        flash("La observación no puede superar 1000 caracteres.", "error")
        return redirect(url_for("payroll_incapacities"))

    with connection_scope() as connection:
        cursor = connection.execute(
            """
            UPDATE incapacity_requests
            SET status = 'completed', payroll_processor_id = ?,
                payroll_processed_at = ?, payroll_note = ?
            WHERE id = ? AND status = 'payroll_pending'
            """,
            (
                g.user["id"],
                datetime.now().astimezone().isoformat(timespec="seconds"),
                note or None,
                request_id,
            ),
        )
        if cursor.rowcount != 1:
            flash("La incapacidad ya fue procesada o no existe.", "error")
            return redirect(url_for("payroll_incapacities"))

    flash("La incapacidad quedó registrada como procesada por Nómina.", "success")
    return redirect(url_for("payroll_incapacities"))


@app.errorhandler(RequestEntityTooLarge)
def request_too_large(_error: RequestEntityTooLarge):
    flash("El archivo supera el límite máximo de 10 MB.", "error")
    user = getattr(g, "user", None)
    if user is None:
        destination = "login"
    else:
        destination = {
            "admin": "home",
            "th": (
                "hr_employee_service_requests"
                if request.path.startswith("/th/solicitudes")
                else "hr_permissions"
            ),
            "payroll": (
                "payroll_employee_service_requests"
                if request.path.startswith("/nomina/desprendibles")
                else (
                    "payroll_incapacities"
                    if request.path.startswith("/nomina/incapacidades")
                    else "payroll_permissions"
                )
            ),
            "employee": (
                "employee_service_requests"
                if request.path.startswith("/solicitudes")
                else "employee_permissions"
            ),
        }[user["role"]]
        if user["role"] == "employee" and request.path.startswith("/incapacidades"):
            destination = "employee_incapacities"
        elif user["role"] == "th" and request.path.startswith("/th/incapacidades"):
            destination = "hr_incapacities"
    return redirect(url_for(destination))


@app.errorhandler(403)
def forbidden(_error):
    return render_template(
        "error.html",
        error_code=403,
        error_title="Acceso no autorizado",
        error_desc="No tienes permiso para ver esta página.",
        error_hint="Si crees que esto es un error, comunícate con el administrador del portal.",
    ), 403


@app.errorhandler(404)
def not_found(_error):
    return render_template(
        "error.html",
        error_code=404,
        error_title="Página no encontrada",
        error_desc="La dirección que ingresaste no existe o el recurso fue eliminado.",
        error_hint=None,
    ), 404


@app.errorhandler(400)
def bad_request(error):
    return render_template(
        "error.html",
        error_code=400,
        error_title="Solicitud no válida",
        error_desc=getattr(error, "description", "La solicitud no pudo procesarse. Vuelve a intentarlo."),
        error_hint=None,
    ), 400


@app.errorhandler(500)
def internal_error(_error):
    return render_template(
        "error.html",
        error_code=500,
        error_title="Error del servidor",
        error_desc="Ocurrió un problema interno. El equipo técnico ha sido notificado.",
        error_hint="Intenta de nuevo en unos minutos.",
    ), 500


def create_initial_admin() -> None:
    cedula = input("Cédula del administrador: ").strip()
    nombre = input("Nombre del administrador: ").strip()
    if not CEDULA_PATTERN.fullmatch(cedula):
        raise SystemExit("La cédula debe contener entre 4 y 20 dígitos.")
    if not nombre or len(nombre) > 120:
        raise SystemExit("Ingrese un nombre válido (máximo 120 caracteres).")

    password = getpass("Contraseña administrativa (mínimo 12 caracteres): ")
    confirmation = getpass("Confirme la contraseña: ")
    if len(password) < 12:
        raise SystemExit(
            "La contraseña administrativa debe tener al menos 12 caracteres."
        )
    if password != confirmation:
        raise SystemExit("Las contraseñas no coinciden.")

    try:
        create_user(cedula, nombre, "admin", generate_password_hash(password))
    except sqlite3.IntegrityError as error:
        raise SystemExit("Ya existe una cuenta con esa cédula.") from error
    print("Cuenta administradora creada.")


def main() -> None:
    parser = argparse.ArgumentParser(description="Portal interno de Talento Humano")
    parser.add_argument(
        "command",
        nargs="?",
        choices=["crear-admin"],
        help="Crear la primera cuenta administradora",
    )
    args = parser.parse_args()
    if args.command == "crear-admin":
        create_initial_admin()
        return

    port = int(os.environ.get("PORTAL_PORT", "8510"))
    serve(app, host="0.0.0.0", port=port)


if __name__ == "__main__":
    main()
