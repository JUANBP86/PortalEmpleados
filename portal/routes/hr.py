from datetime import datetime

from flask import flash, g, redirect, render_template, request, url_for

from portal.application import (
    app,
    build_queue_conditions,
    fetch_permission_requests,
    login_required,
    parse_queue_filters,
    queue_status_options,
    role_required,
)
from portal_db import connection_scope, fetch_employee_service_requests, fetch_incapacity_requests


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
