import secrets
from datetime import datetime, timedelta, timezone

from flask import flash, g, redirect, render_template, request, session, url_for
from werkzeug.security import check_password_hash, generate_password_hash

from portal.application import (
    CEDULA_PATTERN,
    DUMMY_PASSWORD_HASH,
    LOCKOUT_MINUTES,
    MAX_LOGIN_ATTEMPTS,
    app,
    login_required,
)
from portal_db import (
    clear_login_attempts,
    count_recent_failed_attempts,
    get_user_by_cedula,
    record_failed_login,
    update_user_password,
)


@app.route("/login", methods=["GET", "POST"])
def login():
    if g.user is not None:
        return redirect(url_for("home"))

    if request.method == "POST":
        cedula = request.form.get("cedula", "").strip()
        password = request.form.get("password", "")
        remote_addr = request.remote_addr or "unknown"
        generic_error = (
            "No fue posible iniciar sesión. Verifique sus datos o espere unos minutos."
        )

        if (
            not CEDULA_PATTERN.fullmatch(cedula)
            or not password
            or len(password) > 128
        ):
            flash(generic_error, "error")
            return render_template("login.html"), 401

        cutoff = (
            datetime.now(timezone.utc) - timedelta(minutes=LOCKOUT_MINUTES)
        ).strftime("%Y-%m-%d %H:%M:%S")
        attempts = count_recent_failed_attempts(cedula, remote_addr, cutoff)
        user = get_user_by_cedula(cedula)
        password_matches = check_password_hash(
            user["password_hash"] if user else DUMMY_PASSWORD_HASH, password
        )

        if (
            attempts >= MAX_LOGIN_ATTEMPTS
            or user is None
            or not user["active"]
            or (
                app.config["EMPLOYEE_ONLY_MODE"]
                and user["role"] != "employee"
            )
            or not password_matches
        ):
            record_failed_login(cedula, remote_addr)
            flash(generic_error, "error")
            return render_template("login.html"), 401

        clear_login_attempts(cedula)
        session.clear()
        session["user_id"] = user["id"]
        session["csrf_token"] = secrets.token_urlsafe(32)
        session.permanent = True
        destination = (
            "change_password" if user["must_change_password"] else "home"
        )
        return redirect(url_for(destination))

    return render_template("login.html")


@app.route("/cuenta/contrasena", methods=["GET", "POST"])
@login_required
def change_password():
    if request.method == "POST":
        current_password = request.form.get("current_password", "")
        new_password = request.form.get("new_password", "")
        confirmation = request.form.get("confirm_password", "")

        if not check_password_hash(g.user["password_hash"], current_password):
            flash("La contraseña actual no es correcta.", "error")
            return render_template("change_password.html"), 400
        if len(new_password) < 12:
            flash("La nueva contraseña debe tener al menos 12 caracteres.", "error")
            return render_template("change_password.html"), 400
        if len(new_password) > 128:
            flash("La nueva contraseña no puede superar 128 caracteres.", "error")
            return render_template("change_password.html"), 400
        if new_password != confirmation:
            flash("Las contraseñas nuevas no coinciden.", "error")
            return render_template("change_password.html"), 400
        if check_password_hash(g.user["password_hash"], new_password):
            flash("La nueva contraseña debe ser diferente a la actual.", "error")
            return render_template("change_password.html"), 400

        update_user_password(
            g.user["id"], generate_password_hash(new_password)
        )
        flash("Contraseña actualizada correctamente.", "success")
        return redirect(url_for("home"))

    return render_template("change_password.html")


@app.post("/logout")
@login_required
def logout():
    session.clear()
    flash("Sesión cerrada.", "success")
    return redirect(url_for("login"))
