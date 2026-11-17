from flask import abort, flash, g, redirect, render_template, request, url_for

from werkzeug.security import generate_password_hash

from portal.application import CEDULA_PATTERN, admin_required, app
from portal_db import IntegrityError, connection_scope, create_user


@app.get("/admin/usuarios")
@admin_required
def manage_users():
    with connection_scope() as connection:
        users = connection.execute(
            """
            SELECT id, cedula, nombre, role, area, active, created_at
            FROM users
            ORDER BY lower(nombre)
            """
        ).fetchall()
    return render_template("users.html", users=users)


@app.post("/admin/usuarios")
@admin_required
def add_employee():
    cedula = request.form.get("cedula", "").strip()
    nombre = request.form.get("nombre", "").strip()
    area = request.form.get("area", "").strip()
    role = request.form.get("role", "employee")
    if not CEDULA_PATTERN.fullmatch(cedula):
        flash("La cédula debe contener entre 4 y 20 dígitos.", "error")
        return redirect(url_for("manage_users"))
    if not nombre or len(nombre) > 120:
        flash("Ingrese un nombre válido (máximo 120 caracteres).", "error")
        return redirect(url_for("manage_users"))
    if not area or len(area) > 100:
        flash("Ingrese el área o proceso (máximo 100 caracteres).", "error")
        return redirect(url_for("manage_users"))
    if role not in {"admin", "th", "employee", "payroll"}:
        flash("Seleccione un tipo de cuenta válido.", "error")
        return redirect(url_for("manage_users"))

    initial_password = cedula[-4:]
    try:
        create_user(
            cedula,
            nombre,
            role,
            generate_password_hash(initial_password),
            area,
            must_change_password=True,
        )
    except IntegrityError:
        flash("Ya existe una cuenta con esa cédula.", "error")
        return redirect(url_for("manage_users"))

    role_names = {
        "admin": "administrador",
        "th": "Talento Humano",
        "employee": "empleado",
        "payroll": "Nómina",
    }
    flash(f"Cuenta de {role_names[role]} creada.", "success")
    return redirect(url_for("manage_users"))


@app.post("/admin/usuarios/<int:user_id>/desactivar")
@admin_required
def deactivate_user(user_id: int):
    if user_id == g.user["id"]:
        flash("No puede desactivar su propia cuenta.", "error")
        return redirect(url_for("manage_users"))

    with connection_scope() as connection:
        user = connection.execute(
            "SELECT id, role, active FROM users WHERE id = ?", (user_id,)
        ).fetchone()
        if user is None:
            abort(404)
        if user["role"] == "admin" and user["active"]:
            active_admins = connection.execute(
                """
                SELECT COUNT(*) FROM users
                WHERE role = 'admin' AND active = 1
                """
            ).fetchone()[0]
            if active_admins <= 1:
                flash(
                    "Debe quedar al menos una cuenta administradora activa.",
                    "error",
                )
                return redirect(url_for("manage_users"))
        connection.execute(
            "UPDATE users SET active = 0 WHERE id = ?", (user_id,)
        )

    flash("Cuenta desactivada.", "success")
    return redirect(url_for("manage_users"))


@app.post("/admin/usuarios/<int:user_id>/activar")
@admin_required
def activate_user(user_id: int):
    with connection_scope() as connection:
        cursor = connection.execute(
            """
            UPDATE users SET active = 1
            WHERE id = ? AND active = 0
            """,
            (user_id,),
        )
        if cursor.rowcount != 1:
            exists = connection.execute(
                "SELECT 1 FROM users WHERE id = ?", (user_id,)
            ).fetchone()
            if exists is None:
                abort(404)
            flash("La cuenta ya está activa.", "success")
            return redirect(url_for("manage_users"))

    flash("Cuenta reactivada.", "success")
    return redirect(url_for("manage_users"))
