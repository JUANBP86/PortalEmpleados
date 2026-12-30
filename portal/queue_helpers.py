from datetime import date
from urllib.parse import urlparse

from flask import abort, request

from portal_db import connection_scope


def valid_module_url(value: str) -> str:
    parsed = urlparse(value)
    if parsed.scheme not in {"http", "https"} or not parsed.netloc:
        return ""
    return value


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
