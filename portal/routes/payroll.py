from flask import abort, flash, g, make_response, redirect, render_template, request, url_for
import csv
import io
from datetime import date, datetime, timedelta

from portal.settings import app
from portal.queue_helpers import (
    build_queue_conditions,
    fetch_permission_requests,
    parse_queue_filters,
    queue_status_options,
)
from portal.security import login_required, role_required
from portal_db import connection_scope, fetch_employee_service_requests, fetch_incapacity_requests


def _hours_to_biometric_value(duration_hours) -> str:
    total_minutes = round(float(duration_hours or 0) * 60)
    hours, minutes = divmod(total_minutes, 60)
    return f"{hours:02d}:{minutes:02d}"


def _biometric_review_date(reviewed_at: str | None, fallback_date: str) -> str:
    if reviewed_at:
        try:
            return datetime.fromisoformat(reviewed_at).date().isoformat()
        except ValueError:
            return fallback_date
    return fallback_date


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
        "shared/solicitudes_queue.html",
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
        "payroll/permisos.html",
        permission_requests=permission_requests,
        queue_filters=filters,
        queue_statuses=queue_status_options(statuses),
        filtered_count=len(permission_requests),
        read_only=True,
    )


@app.post("/nomina/permisos/<int:request_id>/procesar")
@login_required
@role_required("payroll")
def process_payroll_permission(request_id: int):
    abort(404)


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
        "payroll/incapacidades.html",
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
    current_iso_year, current_iso_week, _ = today.isocalendar()
    week_value = request.args.get(
        "semana", f"{current_iso_year}-W{current_iso_week:02d}"
    )
    try:
        iso_year_text, iso_week_text = week_value.split("-W", 1)
        year = int(iso_year_text)
        week_number = int(iso_week_text)
        if not 2000 <= year <= 2099:
            raise ValueError
        first_day = date.fromisocalendar(year, week_number, 1)
    except ValueError:
        abort(400, description="La semana seleccionada no es válida.")

    last_day = first_day + timedelta(days=6)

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

        motivos_permisos = connection.execute(
            """
            SELECT
                u.cedula,
                pr.requested_date,
                pr.reason_type,
                pr.reason_detail,
                pr.start_time,
                pr.end_time,
                pr.duration_hours
            FROM permission_requests pr
            JOIN users u ON u.id = pr.employee_id
            WHERE pr.status IN ('payroll_pending', 'completed')
              AND pr.requested_date BETWEEN ? AND ?
            ORDER BY u.nombre, pr.requested_date, pr.id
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

    motivos_por_cedula: dict[str, list[str]] = {}
    for row in motivos_permisos:
        motivo = (
            f"{row['reason_type']}: {row['reason_detail']} "
            f"({row['requested_date']}, {row['start_time']}–{row['end_time']}, "
            f"{row['duration_hours']} h)"
        )
        motivos_por_cedula.setdefault(row["cedula"], []).append(motivo)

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
            "motivos_permisos":     "; ".join(motivos_por_cedula.get(row["cedula"], [])),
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
                "motivos_permisos":     "",
            }
        summary[cedula]["num_incapacidades"] = row["num_incapacidades"]
        summary[cedula]["dias_incapacidad"] = row["dias_en_periodo"]

    employees = sorted(summary.values(), key=lambda r: r["nombre"].lower())

    # ── Exportación CSV para el aplicativo de novedades biométricas ─────────
    if request.args.get("formato") == "csv":
        output = io.StringIO(newline="")
        writer = csv.writer(output)
        writer.writerow([
            "SECUENCIA",
            "CODNOM",
            "EMPLEADO",
            "EMPRESA",
            "CENTROCOSTO",
            "GRUPONOV",
            "NOVEDAD",
            "INICIO",
            "FIN",
            "VALOR",
            "FECHA",
            "ESTADO",
        ])

        with connection_scope() as connection:
            permission_novelty_rows = connection.execute(
                """
                SELECT u.nombre AS empleado, u.cedula AS codnom,
                       u.area AS area, pr.requested_date,
                       pr.start_time, pr.end_time, pr.duration_hours,
                       pr.payroll_discount, pr.hr_reviewed_at
                FROM permission_requests pr
                JOIN users u ON u.id = pr.employee_id
                WHERE pr.status IN ('payroll_pending', 'completed')
                  AND pr.requested_date BETWEEN ? AND ?
                ORDER BY pr.requested_date, u.nombre, pr.id
                """,
                (first_day.isoformat(), last_day.isoformat()),
            ).fetchall()

            incapacity_novelty_rows = connection.execute(
                """
                SELECT u.nombre AS empleado, u.cedula AS codnom,
                       u.area AS area, ir.start_date, ir.end_date,
                       ir.duration_days, ir.hr_reviewed_at
                FROM incapacity_requests ir
                JOIN users u ON u.id = ir.employee_id
                WHERE ir.status IN ('payroll_pending', 'completed')
                  AND ir.start_date <= ?
                  AND ir.end_date >= ?
                ORDER BY ir.start_date, u.nombre, ir.id
                """,
                (last_day.isoformat(), first_day.isoformat()),
            ).fetchall()

        novelty_rows = []
        for row in permission_novelty_rows:
            novelty_rows.append({
                "empleado": row["empleado"],
                "codnom": row["codnom"],
                "centrocosto": row["area"] or "",
                "novedad": (
                    "PERMISO REMUNERADO"
                    if row["payroll_discount"] == 1
                    else "PERMISO NO REMUNERADO"
                ),
                "inicio": row["requested_date"],
                "fin": row["requested_date"],
                "valor": _hours_to_biometric_value(row["duration_hours"]),
                "fecha": _biometric_review_date(row["hr_reviewed_at"], row["requested_date"]),
            })

        for row in incapacity_novelty_rows:
            start = max(date.fromisoformat(row["start_date"]), first_day)
            end = min(date.fromisoformat(row["end_date"]), last_day)
            days = (end - start).days + 1
            novelty_rows.append({
                "empleado": row["empleado"],
                "codnom": row["codnom"],
                "centrocosto": row["area"] or "",
                "novedad": "LICENCIA DE",
                "inicio": start.isoformat(),
                "fin": end.isoformat(),
                "valor": f"{days:02d}:00",
                "fecha": _biometric_review_date(row["hr_reviewed_at"], start.isoformat()),
            })

        novelty_rows.sort(
            key=lambda row: (row["inicio"], row["codnom"], row["novedad"])
        )

        for sequence, row in enumerate(novelty_rows, start=1):
            writer.writerow([
                sequence,
                row["codnom"],
                row["empleado"],
                "ABC GOTUPLAS S.A.S",
                row["centrocosto"],
                "NOVEDAD GENERAL",
                row["novedad"],
                row["inicio"],
                row["fin"],
                row["valor"],
                row["fecha"],
                "Aprobada",
            ])

        response = make_response("\ufeff" + output.getvalue())
        response.headers["Content-Type"] = "text/csv; charset=utf-8"
        response.headers["Content-Disposition"] = (
            f'attachment; filename="consolidado-novedades-{year}-S{week_number:02d}.csv"'
        )
        response.headers["Cache-Control"] = "private, no-store"
        return response

    return render_template(
        "payroll/resumen.html",
        employees=employees,
        year=year,
        week_number=week_number,
        week_value=week_value,
        first_day=first_day,
        last_day=last_day,
        today=today,
    )
