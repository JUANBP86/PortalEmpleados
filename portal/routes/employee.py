from datetime import date, datetime, time
from pathlib import Path

from flask import abort, flash, g, redirect, render_template, request, send_file, url_for

from portal.settings import (
    EMPLOYEE_REQUEST_DOCUMENT_DIRECTORY,
    INCAPACITY_SUPPORT_DIRECTORY,
    PERMISSION_REASONS,
    SUPPORT_DIRECTORY,
    app,
)
from portal.security import login_required, role_required
from portal.queue_helpers import fetch_permission_requests
from portal.storage import save_pdf_document, valid_support_file
from portal_db import (
    DatabaseError,
    connection_scope,
    create_employee_service_request,
    create_incapacity_request,
    create_permission_request,
    fetch_employee_service_requests,
    fetch_incapacity_requests,
)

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
        except DatabaseError:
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
        "employee/permisos.html",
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
        except DatabaseError:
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
        "employee/incapacidades.html",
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
        except DatabaseError:
            app.logger.exception("Error registrando solicitud laboral")
            flash("No fue posible registrar la solicitud. Intente de nuevo.", "error")
            return redirect(url_for("employee_service_requests"))

        flash("Solicitud enviada al área responsable.", "success")
        return redirect(url_for("employee_service_requests"))

    requests_for_employee = fetch_employee_service_requests(
        "WHERE sr.employee_id = ?", (g.user["id"],)
    )
    return render_template(
        "employee/solicitudes.html",
        service_requests=requests_for_employee,
        months=(
            "Enero", "Febrero", "Marzo", "Abril", "Mayo", "Junio",
            "Julio", "Agosto", "Septiembre", "Octubre", "Noviembre",
            "Diciembre",
        ),
        current_year=date.today().year,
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
    except DatabaseError:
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
    if g.user["role"] not in {"th", "employee", "payroll"}:
        abort(403)
    with connection_scope() as connection:
        permission = connection.execute(
            """
            SELECT employee_id, support_name, support_path, status
            FROM permission_requests WHERE id = ?
            """,
            (request_id,),
        ).fetchone()
    if permission is None or not permission["support_path"]:
        abort(404)
    if (
        g.user["role"] == "payroll"
        and permission["status"] not in {"payroll_pending", "completed"}
    ):
        abort(404)
    if g.user["role"] == "employee" and permission["employee_id"] != g.user["id"]:
        abort(404)

    support_path = Path(permission["support_path"]).resolve()
    if (
        support_path.parent != SUPPORT_DIRECTORY
        or not support_path.is_file()
    ):
        app.logger.error(
            "Soporte de permiso no encontrado para solicitud %s", request_id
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
            "Formato de soporte no permitido para permiso %s", request_id
        )
        abort(404)
    response = send_file(
        support_path,
        as_attachment=False,
        download_name=permission["support_name"],
        mimetype=mimetype,
    )
    response.headers["Cache-Control"] = "private, no-store"
    response.headers["Pragma"] = "no-cache"
    return response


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
