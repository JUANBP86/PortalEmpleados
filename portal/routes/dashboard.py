import os

from flask import g, redirect, render_template, url_for

from portal.application import app, valid_module_url
from portal_db import connection_scope


@app.get("/")
def home():
    if g.user is None:
        return redirect(url_for("login"))

    if g.user["role"] == "employee":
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
    elif g.user["role"] == "admin":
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
        ]
    elif g.user["role"] == "th":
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
        ]
    else:
        role_title = "Nómina"
        with connection_scope() as connection:
            pending_permisos = connection.execute(
                "SELECT COUNT(*) FROM permission_requests WHERE status = 'payroll_pending'"
            ).fetchone()[0]
            pending_incapacidades = connection.execute(
                "SELECT COUNT(*) FROM incapacity_requests WHERE status = 'payroll_pending'"
            ).fetchone()[0]
            pending_desprendibles = connection.execute(
                "SELECT COUNT(*) FROM employee_service_requests WHERE status = 'pending' AND request_type = 'payslip'"
            ).fetchone()[0]
        modules = [
            {
                "name": "Procesar permisos aprobados",
                "description": "Consulta las decisiones de TH y registra el procesamiento.",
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
                "name": "Resumen mensual de nómina",
                "description": "Consulta novedades del mes por empleado y exporta para Siigo Pymes.",
                "action": "Ver resumen",
                "url": url_for("payroll_summary"),
                "available": True,
                "pending": 0,
            },
        ]
    return render_template(
        "dashboard.html", modules=modules, role_title=role_title
    )




@app.get("/health")
def health():
    return {"status": "ok"}
