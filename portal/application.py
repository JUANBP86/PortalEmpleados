from waitress import serve

from portal.cli import (
    configure_internal_login,
    create_initial_admin,
    promote_existing_admin,
    run_command_line,
)
from portal.queue_helpers import (
    build_queue_conditions,
    fetch_permission_requests,
    parse_queue_filters,
    queue_status_options,
    valid_module_url,
)
from portal.security import admin_required, login_required, role_required
from portal.settings import (
    BASE_DIRECTORY,
    CEDULA_PATTERN,
    DUMMY_PASSWORD_HASH,
    EMPLOYEE_ONLY_ENDPOINTS,
    EMPLOYEE_REQUEST_DOCUMENT_DIRECTORY,
    EMAIL_PATTERN,
    INCAPACITY_SUPPORT_DIRECTORY,
    INTERNAL_LOGIN_MODULES,
    LOCKOUT_MINUTES,
    MAX_LOGIN_ATTEMPTS,
    MAX_SUPPORT_BYTES,
    PERMISSION_REASONS,
    SUPPORT_DIRECTORY,
    WORKER_DOCUMENTS_DIRECTORY,
    app,
)
from portal.storage import save_pdf_document, valid_support_file
from portal.template_filters import (
    format_fecha,
    format_moneda_cop,
    format_nombre_firma,
    format_nombre_saludo,
)

from . import routes


def main() -> None:
    run_command_line(server=serve)
