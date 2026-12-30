import os
from datetime import date

from flask import g, redirect, render_template, request, session, url_for

from portal.queue_helpers import valid_module_url
from portal.settings import app
from portal_db import connection_scope


@app.get("/")
def home():
    if g.user is None:
        return redirect(url_for("login"))

    if len(g.user_modules) > 1 and g.active_module is None:
        return redirect(url_for("select_module"))

    active_module = g.active_module or (
        g.user_modules[0] if g.user_modules else g.user["role"]
    )

    if active_module == "employee":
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
    elif active_module == "admin":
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
            {
                "name": "Trabajadores",
                "description": "Consulta y actualiza la información general del personal.",
                "action": "Gestionar trabajadores",
                "url": url_for("workers_index"),
                "available": True,
            },
            {
                "name": "Bienestar",
                "description": "Consulta iniciativas y recursos de bienestar.",
                "action": "Abrir Bienestar",
                "url": url_for("th_wellbeing"),
                "available": True,
            },
        ]
    elif active_module == "th":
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
            active_incapacities = connection.execute(
                """
                SELECT COUNT(*) FROM incapacity_requests
                WHERE status IN ('pending', 'payroll_pending')
                """
            ).fetchone()[0]
            active_workers = connection.execute(
                """
                SELECT COUNT(*) FROM users WHERE active = 1
                """
            ).fetchone()[0]
            recent_activity = connection.execute(
                """
                SELECT activity_at, employee_name, activity
                FROM (
                    SELECT hr_reviewed_at AS activity_at,
                           employee.nombre AS employee_name,
                           CASE permission.status
                               WHEN 'rejected' THEN 'Permiso rechazado'
                               WHEN 'payroll_pending' THEN 'Permiso aprobado'
                               WHEN 'completed' THEN 'Permiso procesado'
                               ELSE 'Permiso actualizado'
                           END AS activity
                    FROM permission_requests permission
                    JOIN users employee ON employee.id = permission.employee_id
                    WHERE permission.hr_reviewed_at IS NOT NULL

                    UNION ALL

                    SELECT th_preapproved_at AS activity_at,
                           employee.nombre AS employee_name,
                           'Permiso enviado a jefatura' AS activity
                    FROM permission_requests permission
                    JOIN users employee ON employee.id = permission.employee_id
                    WHERE permission.th_preapproved_at IS NOT NULL

                    UNION ALL

                    SELECT hr_reviewed_at AS activity_at,
                           employee.nombre AS employee_name,
                           CASE incapacity.status
                               WHEN 'rejected' THEN 'Incapacidad rechazada'
                               ELSE 'Incapacidad aprobada y enviada a Nómina'
                           END AS activity
                    FROM incapacity_requests incapacity
                    JOIN users employee ON employee.id = incapacity.employee_id
                    WHERE incapacity.hr_reviewed_at IS NOT NULL

                    UNION ALL

                    SELECT service.processed_at AS activity_at,
                           employee.nombre AS employee_name,
                           'Certificación laboral emitida' AS activity
                    FROM employee_service_requests service
                    JOIN users employee ON employee.id = service.employee_id
                    WHERE service.request_type = 'labor_certificate'
                      AND service.status = 'completed'
                      AND service.processed_at IS NOT NULL
                ) activity_log
                ORDER BY activity_at DESC
                LIMIT 8
                """
            ).fetchall()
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
            {
                "name": "Trabajadores",
                "description": "Consulta y actualiza la información general del personal.",
                "action": "Gestionar trabajadores",
                "url": url_for("workers_index"),
                "available": True,
            },
            {
                "name": "Bienestar",
                "description": "Accede a las iniciativas y recursos de bienestar.",
                "action": "Abrir Bienestar",
                "url": url_for("th_wellbeing"),
                "available": True,
            },
        ]
    else:
        role_title = "Nómina"
        with connection_scope() as connection:
            pending_incapacidades = connection.execute(
                "SELECT COUNT(*) FROM incapacity_requests WHERE status = 'payroll_pending'"
            ).fetchone()[0]
            pending_desprendibles = connection.execute(
                "SELECT COUNT(*) FROM employee_service_requests WHERE status = 'pending' AND request_type = 'payslip'"
            ).fetchone()[0]
            pending_permisos = connection.execute(
                "SELECT COUNT(*) FROM permission_requests WHERE status = 'payroll_pending'"
            ).fetchone()[0]
        modules = [
            {
                "name": "Consultar permisos aprobados",
                "description": "Consulta permisos aprobados y sus soportes adjuntos.",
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
            {
                "name": "Resumen semanal de nómina",
                "description": "Consulta novedades de la semana por empleado y descarga el consolidado semanal.",
                "action": "Ver resumen",
                "url": url_for("payroll_summary"),
                "available": True,
                "pending": 0,
            },
        ]
    with connection_scope() as connection:
        manager_count = connection.execute(
            """
            SELECT COUNT(*)
            FROM permission_requests
            WHERE status = 'pending' AND review_stage = 'manager'
              AND assigned_manager_id = ?
            """,
            (g.user["id"],),
        ).fetchone()[0]
        is_area_manager = connection.execute(
            "SELECT 1 FROM area_manager_areas WHERE user_id = ? LIMIT 1",
            (g.user["id"],),
        ).fetchone() is not None
    if is_area_manager:
        modules.append(
            {
                "name": "Revisar permisos de mi área",
                "description": "Revise los permisos preaprobados por Talento Humano.",
                "action": "Ver solicitudes",
                "url": url_for("area_manager_permissions"),
                "available": True,
                "pending": manager_count,
            }
        )
    return render_template(
        "th/dashboard.html"
        if active_module == "th"
        else "shared/dashboard.html",
        modules=modules,
        role_title=role_title,
        today=date.today().isoformat() if active_module == "th" else "",
        th_kpis=(
            [
                {"label": "Permisos pendientes", "value": pending_permisos},
                {"label": "Incapacidades activas", "value": active_incapacities},
                {"label": "Certificaciones por emitir", "value": pending_solicitudes},
                {"label": "Trabajadores activos", "value": active_workers},
            ]
            if active_module == "th"
            else []
        ),
        recent_activity=recent_activity if active_module == "th" else [],
    )


@app.route("/modulos", methods=["GET", "POST"])
def select_module():
    if g.user is None:
        return redirect(url_for("login"))
    if len(g.user_modules) <= 1:
        return redirect(url_for("home"))

    if request.method == "POST":
        selected = request.form.get("module", "")
        if selected not in g.user_modules:
            return redirect(url_for("select_module"))
        session["active_module"] = selected
        g.active_module = selected
        return redirect(url_for("home"))

    modules = {
        "employee": {
            "name": "Empleado",
            "description": "Solicita permisos y consulta tus gestiones.",
        },
        "th": {
            "name": "Talento Humano",
            "description": "Revisa permisos, incapacidades y solicitudes.",
        },
        "payroll": {
            "name": "Nómina",
            "description": "Consulta novedades, soportes y trámites de nómina.",
        },
        "admin": {
            "name": "Administración",
            "description": "Administra usuarios y accesos del portal.",
        },
    }
    module_options = [
        {"code": code, **modules[code]} for code in g.user_modules
    ]
    return render_template(
        "shared/select_module.html", module_options=module_options
    )




@app.get("/health")
def health():
    return {"status": "ok"}
