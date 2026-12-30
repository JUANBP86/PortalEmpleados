import hmac
import secrets
from functools import wraps

from flask import abort, g, redirect, request, session, url_for

from portal_db import get_user_by_id, get_user_modules
from portal.settings import EMPLOYEE_ONLY_ENDPOINTS, app


@app.before_request
def load_user_and_check_csrf():
    user_id = session.get("user_id")
    g.user = get_user_by_id(user_id) if isinstance(user_id, int) else None
    g.user_modules = get_user_modules(user_id) if g.user else []
    g.active_module = session.get("active_module")
    if g.active_module not in g.user_modules:
        g.active_module = None
        session.pop("active_module", None)
    if len(g.user_modules) == 1:
        g.active_module = g.user_modules[0]
        session["active_module"] = g.active_module
    if user_id is not None and (
        g.user is None
        or not g.user["active"]
        or (
            app.config["EMPLOYEE_ONLY_MODE"]
            and "employee" not in g.user_modules
        )
    ):
        session.clear()
        g.user = None

    if (
        app.config["EMPLOYEE_ONLY_MODE"]
        and request.endpoint not in EMPLOYEE_ONLY_ENDPOINTS
    ):
        abort(404)

    session.setdefault("csrf_token", secrets.token_urlsafe(32))
    if request.method == "POST":
        submitted_token = request.form.get("csrf_token", "")
        if not hmac.compare_digest(
            submitted_token, session.get("csrf_token", "")
        ):
            abort(400, description="La solicitud expiró. Recargue la página.")

    if (
        g.user is not None
        and g.user["must_change_password"]
        and request.endpoint
        not in {
            "change_password",
            "logout",
            "static",
            "health",
        }
    ):
        return redirect(url_for("change_password"))


@app.context_processor
def inject_template_context() -> dict[str, object]:
    return {
        "csrf_token": session.get("csrf_token", ""),
        "current_user": getattr(g, "user", None),
        "g": g,
    }


@app.after_request
def add_security_headers(response):
    response.headers["X-Content-Type-Options"] = "nosniff"
    response.headers["X-Frame-Options"] = "DENY"
    response.headers["Referrer-Policy"] = "same-origin"
    response.headers["Content-Security-Policy"] = (
        "default-src 'self'; style-src 'self'; form-action 'self'; "
        "frame-ancestors 'none'; base-uri 'self'; object-src 'none'"
    )
    return response


def login_required(function):
    @wraps(function)
    def wrapped(*args, **kwargs):
        if g.user is None:
            return redirect(url_for("login"))
        return function(*args, **kwargs)

    return wrapped


def admin_required(function):
    @wraps(function)
    @login_required
    def wrapped(*args, **kwargs):
        if (
            "admin" not in getattr(g, "user_modules", [])
            or g.active_module != "admin"
        ):
            abort(403)
        return function(*args, **kwargs)

    return wrapped


def role_required(*roles):
    def decorate(function):
        @wraps(function)
        def wrapped(*args, **kwargs):
            role_to_module = {
                "employee": "employee",
                "th": "th",
                "payroll": "payroll",
                "admin": "admin",
            }
            allowed_modules = {role_to_module[role] for role in roles}
            if (
                g.active_module not in allowed_modules
                or g.active_module not in getattr(g, "user_modules", [])
            ):
                abort(403)
            return function(*args, **kwargs)

        return wrapped

    return decorate
