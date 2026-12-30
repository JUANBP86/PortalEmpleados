from datetime import datetime
import unicodedata

from flask import abort, flash, g, redirect, render_template, request, url_for

from portal.settings import app
from portal.queue_helpers import (
    build_queue_conditions,
    fetch_permission_requests,
    parse_queue_filters,
    queue_status_options,
)
from portal.security import login_required, role_required
from portal.template_filters import format_nombre_firma
from portal_db import connection_scope, fetch_employee_service_requests, fetch_incapacity_requests


@app.get("/th/bienestar")
@login_required
@role_required("th", "admin")
def th_wellbeing():
    return render_template("th/bienestar.html")


@app.get("/th/solicitudes")
@login_required
@role_required("th")
def hr_employee_service_requests():
    statuses = ("todos", "pending", "completed")
    filters = parse_queue_filters(statuses)
    conditions, parameters = build_queue_conditions(
        filters,
        "sr.status",
        "substr(sr.created_at, 1, 10)",
    )
    conditions.insert(0, "sr.request_type = ?")
    service_requests = fetch_employee_service_requests(
        "WHERE " + " AND ".join(conditions),
        ("labor_certificate",) + parameters,
    )
    return render_template(
        "shared/solicitudes_queue.html",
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
    with connection_scope() as connection:
        manager_rows = connection.execute(
            """
            SELECT manager.id, manager.nombre, assignments.area
            FROM area_manager_areas assignments
            JOIN users manager ON manager.id = assignments.user_id
            WHERE manager.active = 1
            ORDER BY lower(manager.nombre)
            """
        ).fetchall()
    manager_options_by_area = {}
    for row in manager_rows:
        manager_options_by_area.setdefault(
            _area_key(row["area"]), []
        ).append(row)
    manager_options_by_request = {}
    production_request_ids = set()
    for item in permission_requests:
        if _is_production_area(item["employee_area"]):
            production_request_ids.add(item["id"])
            manager_options_by_request[item["id"]] = manager_options_by_area.get(
                _area_key(item["employee_area"]), []
            )
    return render_template(
        "th/permisos.html",
        permission_requests=permission_requests,
        manager_options_by_request=manager_options_by_request,
        production_request_ids=production_request_ids,
        queue_filters=filters,
        queue_statuses=queue_status_options(statuses),
        filtered_count=len(permission_requests),
    )


def _area_key(area: str | None) -> str:
    normalized = unicodedata.normalize("NFKD", area or "")
    return "".join(char for char in normalized if not unicodedata.combining(char)).strip().casefold()


def _is_production_area(area: str | None) -> bool:
    return _area_key(area) == "produccion"


@app.post("/th/permisos/<int:request_id>/preaprobar")
@login_required
@role_required("th")
def preapprove_permission(request_id: int):
    note = request.form.get("note", "").strip()
    try:
        manager_id = int(request.form.get("manager_id", ""))
    except ValueError:
        flash("Seleccione el jefe inmediato que revisará el permiso.", "error")
        return redirect(url_for("hr_permissions"))
    if len(note) > 1000:
        flash("La observación no puede superar 1000 caracteres.", "error")
        return redirect(url_for("hr_permissions"))

    now = datetime.now().astimezone().isoformat(timespec="seconds")
    with connection_scope() as connection:
        permission = connection.execute(
            """
            SELECT pr.status, pr.review_stage, employee.area
            FROM permission_requests pr
            JOIN users employee ON employee.id = pr.employee_id
            WHERE pr.id = ?
            """,
            (request_id,),
        ).fetchone()
        if permission is None:
            abort(404)
        if (
            permission["status"] != "pending"
            or permission["review_stage"] not in {"th_initial", "manager"}
            or not _is_production_area(permission["area"])
        ):
            flash("La solicitud no está disponible para preaprobación.", "error")
            return redirect(url_for("hr_permissions"))
        manager_areas = connection.execute(
            """
            SELECT assignments.area
            FROM area_manager_areas assignments
            JOIN users manager ON manager.id = assignments.user_id
            WHERE assignments.user_id = ?
              AND manager.active = 1
            """,
            (manager_id,),
        ).fetchall()
        if not any(
            _area_key(row["area"]) == _area_key(permission["area"])
            for row in manager_areas
        ):
            flash("El jefe seleccionado no está asignado al área del empleado.", "error")
            return redirect(url_for("hr_permissions"))
        cursor = connection.execute(
            """
            UPDATE permission_requests
            SET review_stage = 'manager', assigned_manager_id = ?,
                th_previewer_id = ?, th_preapproved_at = ?,
                th_preapproval_note = ?
            WHERE id = ? AND status = 'pending'
              AND review_stage = ?
            """,
            (
                manager_id,
                g.user["id"],
                now,
                note or None,
                request_id,
                permission["review_stage"],
            ),
        )
        if cursor.rowcount != 1:
            flash("La solicitud ya fue procesada o no existe.", "error")
            return redirect(url_for("hr_permissions"))

    flash("Permiso preaprobado y enviado al jefe del área.", "success")
    return redirect(url_for("hr_permissions"))


@app.get("/jefe/permisos")
@login_required
def area_manager_permissions():
    with connection_scope() as connection:
        manager_areas = connection.execute(
            "SELECT area FROM area_manager_areas WHERE user_id = ?",
            (g.user["id"],),
        ).fetchall()
    if not manager_areas:
        abort(403)

    permission_requests = fetch_permission_requests(
        """
        WHERE pr.status = 'pending'
          AND pr.review_stage = 'manager'
          AND pr.assigned_manager_id = ?
        """,
        (g.user["id"],),
    )
    return render_template(
        "manager/permisos.html",
        permission_requests=permission_requests,
    )


@app.post("/jefe/permisos/<int:request_id>/decision")
@login_required
def area_manager_review_permission(request_id: int):
    decision = request.form.get("decision", "")
    note = request.form.get("note", "").strip()
    if decision not in {"approve", "reject"} or len(note) > 1000:
        flash("La decisión o la observación no es válida.", "error")
        return redirect(url_for("area_manager_permissions"))

    now = datetime.now().astimezone().isoformat(timespec="seconds")
    with connection_scope() as connection:
        assigned = connection.execute(
            """
            SELECT employee.area AS employee_area, assignments.area AS manager_area
            FROM permission_requests pr
            JOIN area_manager_areas assignments
              ON assignments.user_id = pr.assigned_manager_id
            JOIN users employee ON employee.id = pr.employee_id
            WHERE pr.id = ? AND pr.assigned_manager_id = ?
              AND pr.status = 'pending' AND pr.review_stage = 'manager'
            """,
            (request_id, g.user["id"]),
        ).fetchall()
        if not any(
            _area_key(row["manager_area"]) == _area_key(row["employee_area"])
            for row in assigned
        ):
            flash("La solicitud ya no está asignada a usted.", "error")
            return redirect(url_for("area_manager_permissions"))
        cursor = connection.execute(
            """
            UPDATE permission_requests
            SET status = CASE WHEN ? = 'reject' THEN 'rejected' ELSE 'pending' END,
                review_stage = CASE WHEN ? = 'approve' THEN 'th_final' ELSE 'manager' END,
                manager_reviewer_id = ?, manager_reviewed_at = ?,
                manager_decision = ?, manager_note = ?
            WHERE id = ? AND assigned_manager_id = ?
              AND status = 'pending' AND review_stage = 'manager'
            """,
            (
                decision,
                decision,
                g.user["id"],
                now,
                decision,
                note or None,
                request_id,
                g.user["id"],
            ),
        )
        if cursor.rowcount != 1:
            flash("La solicitud ya fue procesada.", "error")
            return redirect(url_for("area_manager_permissions"))

    flash(
        "Permiso aprobado por el jefe y enviado a TH para aprobación final."
        if decision == "approve"
        else "Permiso rechazado por el jefe del área.",
        "success",
    )
    return redirect(url_for("area_manager_permissions"))


@app.post("/th/permisos/<int:request_id>/decision")
@login_required
@role_required("th")
def review_permission(request_id: int):
    decision = request.form.get("decision", "")
    note = request.form.get("note", "").strip()
    signature_confirmation = request.form.get("hr_signature_confirmation")
    discount_value = request.form.get("payroll_discount", "")
    signature_name = format_nombre_firma(g.user["nombre"])
    if signature_confirmation != "yes":
        flash("Confirme la firma antes de registrar la decisión.", "error")
        return redirect(url_for("hr_permissions"))
    if decision not in {"approve", "reject"} or len(note) > 1000:
        flash("La decisión o la observación no es válida.", "error")
        return redirect(url_for("hr_permissions"))
    if decision == "reject" and not note:
        flash("Indique el motivo del rechazo.", "error")
        return redirect(url_for("hr_permissions"))
    if decision == "approve" and discount_value not in {"yes", "no"}:
        flash("Indique si el permiso genera descuento salarial.", "error")
        return redirect(url_for("hr_permissions"))

    new_status = "payroll_pending" if decision == "approve" else "rejected"
    payroll_discount = (
        1 if discount_value == "yes" else 0
    ) if decision == "approve" else None
    with connection_scope() as connection:
        permission = connection.execute(
            """
            SELECT pr.review_stage, employee.area
            FROM permission_requests pr
            JOIN users employee ON employee.id = pr.employee_id
            WHERE pr.id = ? AND pr.status = 'pending'
            """,
            (request_id,),
        ).fetchone()
        if permission is None:
            flash("La solicitud ya fue procesada o no existe.", "error")
            return redirect(url_for("hr_permissions"))
        expected_stage = (
            "th_final" if _is_production_area(permission["area"]) else "th_initial"
        )
        if permission["review_stage"] != expected_stage:
            flash("La solicitud debe completar primero la revisión del jefe del área.", "error")
            return redirect(url_for("hr_permissions"))
        cursor = connection.execute(
            """
            UPDATE permission_requests
            SET status = ?, payroll_discount = ?, hr_reviewer_id = ?,
                hr_reviewed_at = ?, hr_signature_name = ?, hr_note = ?
            WHERE id = ? AND status = 'pending' AND review_stage = ?
            """,
            (
                new_status,
                payroll_discount,
                g.user["id"],
                datetime.now().astimezone().isoformat(timespec="seconds"),
                signature_name,
                note or None,
                request_id,
                expected_stage,
            ),
        )
        if cursor.rowcount != 1:
            flash("La solicitud ya fue procesada o no existe.", "error")
            return redirect(url_for("hr_permissions"))

    flash(
        "Permiso aprobado y disponible en el consolidado de Nómina."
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
        "th/incapacidades.html",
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
