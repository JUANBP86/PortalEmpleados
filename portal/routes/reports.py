import csv
import io
from datetime import date

from flask import abort, make_response, render_template, request

from portal.security import login_required, role_required
from portal.settings import app
from portal_db import connection_scope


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
        "th/reportes.html",
        permission_requests=permission_rows,
        incapacity_requests=incapacity_rows,
        date_from=date_from,
        date_to=date_to,
        request_type=request_type,
        selected_status=status,
        status_labels=status_labels,
    )
