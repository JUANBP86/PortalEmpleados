import logging
import os
import re
import secrets
from datetime import timedelta
from pathlib import Path

from dotenv import load_dotenv

load_dotenv()

from flask import Flask
from werkzeug.security import generate_password_hash

from portal_db import init_db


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
        BASE_DIRECTORY / "instance" / "soportes_incapacidades",
    )
).resolve()
EMPLOYEE_REQUEST_DOCUMENT_DIRECTORY = Path(
    os.environ.get(
        "PORTAL_EMPLOYEE_REQUEST_DOCUMENTS_DIR",
        BASE_DIRECTORY / "instance" / "documentos_solicitudes",
    )
).resolve()
worker_documents_directory = Path(
    os.environ.get(
        "PORTAL_WORKER_DOCUMENTS_DIR",
        BASE_DIRECTORY / "instance" / "documentos_trabajadores",
    )
)
if not worker_documents_directory.is_absolute():
    worker_documents_directory = BASE_DIRECTORY / worker_documents_directory
WORKER_DOCUMENTS_DIRECTORY = worker_documents_directory.resolve()
try:
    WORKER_DOCUMENTS_DIRECTORY.relative_to(Path(app.static_folder).resolve())
except ValueError:
    pass
else:
    raise RuntimeError(
        "PORTAL_WORKER_DOCUMENTS_DIR debe estar fuera del directorio static."
    )
DUMMY_PASSWORD_HASH = generate_password_hash(secrets.token_urlsafe(24))

init_db()
