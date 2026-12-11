from flask import flash, g, redirect, render_template, request, url_for
from werkzeug.exceptions import RequestEntityTooLarge


from portal.application import app


@app.errorhandler(RequestEntityTooLarge)
def request_too_large(_error: RequestEntityTooLarge):
    flash("El archivo supera el límite máximo de 10 MB.", "error")
    user = getattr(g, "user", None)
    if user is None:
        destination = "login"
    else:
        destination = {
            "admin": "home",
            "th": (
                "hr_employee_service_requests"
                if request.path.startswith("/th/solicitudes")
                else "hr_permissions"
            ),
            "payroll": (
                "payroll_employee_service_requests"
                if request.path.startswith("/nomina/desprendibles")
                else (
                    "payroll_incapacities"
                    if request.path.startswith("/nomina/incapacidades")
                    else "payroll_permissions"
                )
            ),
            "employee": (
                "employee_service_requests"
                if request.path.startswith("/solicitudes")
                else "employee_permissions"
            ),
        }[user["role"]]
        if user["role"] == "employee" and request.path.startswith("/incapacidades"):
            destination = "employee_incapacities"
        elif user["role"] == "th" and request.path.startswith("/th/incapacidades"):
            destination = "hr_incapacities"
    return redirect(url_for(destination))


@app.errorhandler(403)
def forbidden(_error):
    return render_template(
        "shared/error.html",
        error_code=403,
        error_title="Acceso no autorizado",
        error_desc="No tienes permiso para ver esta página.",
        error_hint="Si crees que esto es un error, comunícate con el administrador del portal.",
    ), 403


@app.errorhandler(404)
def not_found(_error):
    return render_template(
        "shared/error.html",
        error_code=404,
        error_title="Página no encontrada",
        error_desc="La dirección que ingresaste no existe o el recurso fue eliminado.",
        error_hint=None,
    ), 404


@app.errorhandler(400)
def bad_request(error):
    return render_template(
        "shared/error.html",
        error_code=400,
        error_title="Solicitud no válida",
        error_desc=getattr(error, "description", "La solicitud no pudo procesarse. Vuelve a intentarlo."),
        error_hint=None,
    ), 400


@app.errorhandler(500)
def internal_error(_error):
    return render_template(
        "shared/error.html",
        error_code=500,
        error_title="Error del servidor",
        error_desc="Ocurrió un problema interno. El equipo técnico ha sido notificado.",
        error_hint="Intenta de nuevo en unos minutos.",
    ), 500
