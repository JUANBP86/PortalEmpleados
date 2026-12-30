import secrets
from datetime import datetime, timedelta, timezone

from flask import flash, g, redirect, render_template, request, session, url_for
from werkzeug.security import check_password_hash, generate_password_hash

from portal.settings import (
    CEDULA_PATTERN,
    DUMMY_PASSWORD_HASH,
    EMAIL_PATTERN,
    INTERNAL_LOGIN_MODULES,
    LOCKOUT_MINUTES,
    MAX_LOGIN_ATTEMPTS,
    app,
)
from portal.security import login_required
from portal_db import (
    clear_login_attempts,
    count_recent_failed_attempts,
    get_user_by_login,
    get_user_modules,
    record_failed_login,
    update_user_password,
)


@app.route("/login", methods=["GET", "POST"])
def login():
    if g.user is not None:
        return redirect(url_for("home"))

    if request.method == "POST":
        identifier = request.form.get("identifier", "").strip()
        password = request.form.get("password", "")
        remote_addr = request.remote_addr or "unknown"
        generic_error = (
            "No fue posible iniciar sesión. Verifique sus datos o espere unos minutos."
        )

        if (
            not (
                CEDULA_PATTERN.fullmatch(identifier)
                or EMAIL_PATTERN.fullmatch(identifier)
            )
            or not password
            or len(password) > 128
        ):
            flash(generic_error, "error")
            return render_template("auth/login.html"), 401

        cutoff = (
            datetime.now(timezone.utc) - timedelta(minutes=LOCKOUT_MINUTES)
        ).strftime("%Y-%m-%d %H:%M:%S")
        attempts = count_recent_failed_attempts(
            identifier.lower(), remote_addr, cutoff
        )
        user = get_user_by_login(identifier)
        password_matches = check_password_hash(
            user["password_hash"] if user else DUMMY_PASSWORD_HASH, password
        )
        user_modules = get_user_modules(user["id"]) if user else []
        needs_corporate_email = bool(
            INTERNAL_LOGIN_MODULES.intersection(user_modules)
        )
        valid_login_identifier = user is not None and (
            identifier.lower() == (user["email"] or "").lower()
            if needs_corporate_email
            else identifier == user["cedula"]
        )

        if (
            attempts >= MAX_LOGIN_ATTEMPTS
            or user is None
            or not user["active"]
            or not valid_login_identifier
            or (
                app.config["EMPLOYEE_ONLY_MODE"]
                and "employee" not in user_modules
            )
            or not password_matches
        ):
            record_failed_login(identifier.lower(), remote_addr)
            flash(generic_error, "error")
            return render_template("auth/login.html"), 401

        clear_login_attempts(identifier.lower())
        session.clear()
        session["user_id"] = user["id"]
        session["csrf_token"] = secrets.token_urlsafe(32)
        session.permanent = True
        destination = (
            "change_password" if user["must_change_password"] else "home"
        )
        return redirect(url_for(destination))

    return render_template("auth/login.html")


@app.route("/cuenta/contrasena", methods=["GET", "POST"])
@login_required
def change_password():
    if request.method == "POST":
        current_password = request.form.get("current_password", "")
        new_password = request.form.get("new_password", "")
        confirmation = request.form.get("confirm_password", "")

        if not check_password_hash(g.user["password_hash"], current_password):
            flash("La contraseña actual no es correcta.", "error")
            return render_template("auth/change_password.html"), 400
        if len(new_password) < 6:
            flash("La nueva contraseña debe tener al menos 6 caracteres.", "error")
            return render_template("auth/change_password.html"), 400
        if len(new_password) > 128:
            flash("La nueva contraseña no puede superar 128 caracteres.", "error")
            return render_template("auth/change_password.html"), 400
        if new_password != confirmation:
            flash("Las contraseñas nuevas no coinciden.", "error")
            return render_template("auth/change_password.html"), 400
        if check_password_hash(g.user["password_hash"], new_password):
            flash("La nueva contraseña debe ser diferente a la actual.", "error")
            return render_template("auth/change_password.html"), 400

        update_user_password(
            g.user["id"], generate_password_hash(new_password)
        )
        flash("Contraseña actualizada correctamente.", "success")
        return redirect(url_for("home"))

    return render_template("auth/change_password.html")


@app.post("/logout")
@login_required
def logout():
    session.clear()
    flash("Sesión cerrada.", "success")
    return redirect(url_for("login"))
