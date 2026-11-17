from flask import abort, flash, g, make_response, redirect, render_template, request, url_for
import csv
import io
from datetime import date, datetime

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


@app.get("/nomina/desprendibles")
@login_required
@role_required("payroll")
def payroll_employee_service_requests():
    statuses = ("pending", "completed")
    filters = parse_queue_filters(statuses, default_status="pending")
    conditions, parameters = build_queue_conditions(
        filters,
        "sr.status",
        "substr(sr.created_at, 1, 10)",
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


@app.get("/nomina/resumen")
@login_required
@role_required("payroll", "admin", "th")
def payroll_summary():
    today = date.today()
    # Leer mes/año de query string, default = mes actual
    try:
        year  = int(request.args.get("anio",  today.year))
        month = int(request.args.get("mes",   today.month))
        if not (2000 <= year <= 2099 and 1 <= month <= 12):
            raise ValueError
    except ValueError:
        abort(400, description="Mes o año no válidos.")

    # Primer y último día del período
    first_day = date(year, month, 1)
    import calendar as _cal
    last_day  = date(year, month, _cal.monthrange(year, month)[1])

    with connection_scope() as connection:
        # Permisos aprobados (payroll_pending o completed) en el período
        permisos = connection.execute(
            """
            SELECT
                u.cedula,
                u.nombre,
                u.area,
                COUNT(*)                                        AS num_permisos,
                ROUND(SUM(pr.duration_hours), 2)               AS total_horas,
                ROUND(SUM(CASE WHEN pr.payroll_discount = 1
                               THEN pr.duration_hours ELSE 0 END), 2)
                                                               AS horas_descontables,
                ROUND(SUM(CASE WHEN pr.payroll_discount = 0
                               THEN pr.duration_hours ELSE 0 END), 2)
                                                               AS horas_no_descontables
            FROM permission_requests pr
            JOIN users u ON u.id = pr.employee_id
            WHERE pr.status IN ('payroll_pending', 'completed')
              AND pr.requested_date BETWEEN ? AND ?
            GROUP BY u.id
            ORDER BY lower(u.nombre)
            """,
            (first_day.isoformat(), last_day.isoformat()),
        ).fetchall()

        # Incapacidades aprobadas en el período (se solapan o caen dentro)
        incapacidades = connection.execute(
            """
            SELECT
                u.cedula,
                u.nombre,
                u.area,
                ir.start_date,
                ir.end_date
            FROM incapacity_requests ir
            JOIN users u ON u.id = ir.employee_id
            WHERE ir.status IN ('payroll_pending', 'completed')
              AND ir.start_date <= ?
              AND ir.end_date   >= ?
            ORDER BY lower(u.nombre)
            """,
            (last_day.isoformat(), first_day.isoformat()),
        ).fetchall()

    incapacity_totals = {}
    for row in incapacidades:
        employee = incapacity_totals.setdefault(
            row["cedula"],
            {
                "nombre": row["nombre"],
                "area": row["area"],
                "num_incapacidades": 0,
                "dias_en_periodo": 0,
            },
        )
        start = max(date.fromisoformat(row["start_date"]), first_day)
        end = min(date.fromisoformat(row["end_date"]), last_day)
        employee["num_incapacidades"] += 1
        employee["dias_en_periodo"] += (end - start).days + 1

    # Combinar en un dict por cédula
    summary: dict[str, dict] = {}

    for row in permisos:
        summary[row["cedula"]] = {
            "cedula":               row["cedula"],
            "nombre":               row["nombre"],
            "area":                 row["area"] or "—",
            "num_permisos":         row["num_permisos"],
            "total_horas":          row["total_horas"] or 0,
            "horas_descontables":   row["horas_descontables"] or 0,
            "horas_no_descontables":row["horas_no_descontables"] or 0,
            "num_incapacidades":    0,
            "dias_incapacidad":     0,
        }

    for cedula, row in incapacity_totals.items():
        if cedula not in summary:
            summary[cedula] = {
                "cedula":               cedula,
                "nombre":               row["nombre"],
                "area":                 row["area"] or "—",
                "num_permisos":         0,
                "total_horas":          0,
                "horas_descontables":   0,
                "horas_no_descontables":0,
                "num_incapacidades":    0,
                "dias_incapacidad":     0,
            }
        summary[cedula]["num_incapacidades"] = row["num_incapacidades"]
        summary[cedula]["dias_incapacidad"] = row["dias_en_periodo"]

    employees = sorted(summary.values(), key=lambda r: r["nombre"].lower())

    # ── Exportación CSV para guía Siigo ──────────────────────────────────────
    if request.args.get("formato") == "csv":
        _MONTH_NAMES_FULL = (
            "", "Enero", "Febrero", "Marzo", "Abril", "Mayo", "Junio",
            "Julio", "Agosto", "Septiembre", "Octubre", "Noviembre", "Diciembre",
        )
        periodo = f"{_MONTH_NAMES_FULL[month]} {year}"

        output = io.StringIO(newline="")
        writer = csv.writer(output)

        # Encabezado informativo
        writer.writerow(["RESUMEN DE NOVEDADES DE NÓMINA"])
        writer.writerow([f"Período: {periodo}"])
        writer.writerow(["Generado por: Portal de Talento Humano - GOTUPLAS"])
        writer.writerow([])

        # Encabezados de columnas (orientados a Siigo: NIT = cédula)
        writer.writerow([
            "NIT (Cédula)",
            "Nombre empleado",
            "Área / Proceso",
            "N° permisos",
            "Total horas permiso",
            "Horas descontables",
            "Horas NO descontables",
            "N° incapacidades",
            "Días incapacidad en período",
            "Observaciones",
        ])

        for emp in employees:
            obs_parts = []
            if emp["horas_descontables"] > 0:
                obs_parts.append(
                    f"{emp['horas_descontables']}h descuento"
                )
            if emp["dias_incapacidad"] > 0:
                obs_parts.append(
                    f"{emp['dias_incapacidad']} días incap."
                )
            writer.writerow([
                emp["cedula"],
                emp["nombre"],
                emp["area"],
                emp["num_permisos"],
                emp["total_horas"],
                emp["horas_descontables"],
                emp["horas_no_descontables"],
                emp["num_incapacidades"],
                emp["dias_incapacidad"],
                ", ".join(obs_parts) or "Sin novedades descontables",
            ])

        # Fila de totales
        writer.writerow([])
        writer.writerow([
            "TOTALES", "", "",
            sum(e["num_permisos"]       for e in employees),
            sum(e["total_horas"]        for e in employees),
            sum(e["horas_descontables"] for e in employees),
            sum(e["horas_no_descontables"] for e in employees),
            sum(e["num_incapacidades"]  for e in employees),
            sum(e["dias_incapacidad"]   for e in employees),
            "",
        ])

        response = make_response("\ufeff" + output.getvalue())
        response.headers["Content-Type"] = "text/csv; charset=utf-8"
        response.headers["Content-Disposition"] = (
            f'attachment; filename="novedades-nomina-{year}-{month:02d}.csv"'
        )
        response.headers["Cache-Control"] = "private, no-store"
        return response

    _MONTH_NAMES_FULL = (
        "", "Enero", "Febrero", "Marzo", "Abril", "Mayo", "Junio",
        "Julio", "Agosto", "Septiembre", "Octubre", "Noviembre", "Diciembre",
    )

    return render_template(
        "nomina_resumen.html",
        employees=employees,
        year=year,
        month=month,
        month_name=_MONTH_NAMES_FULL[month],
        first_day=first_day,
        last_day=last_day,
        today=today,
    )
