from flask import abort, flash, g, redirect, render_template, request, url_for

from werkzeug.security import generate_password_hash

from portal.settings import (
    CEDULA_PATTERN,
    EMAIL_PATTERN,
    INTERNAL_LOGIN_MODULES,
    app,
)
from portal.security import admin_required
from portal_db import (
    IntegrityError,
    connection_scope,
    create_user,
    get_area_manager_areas,
    update_user_email,
    update_user_modules,
    update_area_manager_areas,
    update_user_password,
)


@app.get("/admin/usuarios")
@admin_required
def manage_users():
    search = request.args.get("buscar", "").strip()[:120]
    search_pattern = "%" + search.replace("!", "!!").replace("%", "!%").replace("_", "!_") + "%"
    with connection_scope() as connection:
        users = connection.execute(
            """
            SELECT id, cedula, nombre, role, area, email, active, created_at
            FROM users
            WHERE ? = ''
               OR lower(nombre) LIKE lower(?) ESCAPE '!'
               OR cedula LIKE ? ESCAPE '!'
               OR lower(coalesce(email, '')) LIKE lower(?) ESCAPE '!'
            ORDER BY lower(nombre)
            """,
            (search, search_pattern, search_pattern, search_pattern),
        ).fetchall()
        module_rows = connection.execute(
            """
            SELECT user_id, module
            FROM user_module_permissions
            """
        ).fetchall()
        available_areas = [
            row["area"]
            for row in connection.execute(
                """
                SELECT area
                FROM (
                    SELECT DISTINCT area
                    FROM users
                    WHERE trim(area) <> ''
                ) AS user_areas
                ORDER BY lower(area)
                """
            ).fetchall()
        ]
    user_modules = {}
    for row in module_rows:
        user_modules.setdefault(row["user_id"], set()).add(row["module"])
    return render_template(
        "admin/users.html",
        users=users,
        user_modules=user_modules,
        manager_areas=get_area_manager_areas(),
        available_areas=available_areas,
        user_search=search,
    )


@app.post("/admin/usuarios")
@admin_required
def add_employee():
    user_search = request.form.get("user_search", "").strip()[:120]
    cedula = request.form.get("cedula", "").strip()
    nombre = request.form.get("nombre", "").strip()
    area = request.form.get("area", "").strip()
    role = request.form.get("role", "employee")
    modules = set(request.form.getlist("modules"))
    if not CEDULA_PATTERN.fullmatch(cedula):
        flash("La cédula debe contener entre 4 y 20 dígitos.", "error")
        return redirect(url_for("manage_users", buscar=user_search))
    if not nombre or len(nombre) > 120:
        flash("Ingrese un nombre válido (máximo 120 caracteres).", "error")
        return redirect(url_for("manage_users", buscar=user_search))
    if not area or len(area) > 100:
        flash("Ingrese el área o proceso (máximo 100 caracteres).", "error")
        return redirect(url_for("manage_users", buscar=user_search))
    if role not in {"admin", "th", "employee", "payroll"}:
        flash("Seleccione un tipo de cuenta válido.", "error")
        return redirect(url_for("manage_users", buscar=user_search))
    if not modules:
        modules = {
            {"th": "th", "payroll": "payroll", "admin": "admin"}.get(
                role, "employee"
            )
        }
    if not modules.issubset({"employee", "th", "payroll", "admin"}):
        flash("Seleccione módulos válidos.", "error")
        return redirect(url_for("manage_users", buscar=user_search))

    email = request.form.get("email", "").strip().lower()
    initial_password = request.form.get("initial_password", "")
    requires_internal_login = bool(INTERNAL_LOGIN_MODULES.intersection(modules))
    if email and (
        len(email) > 254 or not EMAIL_PATTERN.fullmatch(email)
    ):
        flash("Ingrese un correo corporativo válido.", "error")
        return redirect(url_for("manage_users", buscar=user_search))
    if requires_internal_login and not email:
        flash(
            "Las cuentas con acceso interno deben tener correo corporativo.",
            "error",
        )
        return redirect(url_for("manage_users", buscar=user_search))
    if requires_internal_login and (
        len(initial_password) < 6 or len(initial_password) > 128
    ):
        flash(
            "Defina una contraseña temporal de entre 6 y 128 caracteres.",
            "error",
        )
        return redirect(url_for("manage_users", buscar=user_search))
    if not requires_internal_login:
        initial_password = cedula[-4:]
    try:
        create_user(
            cedula,
            nombre,
            role,
            generate_password_hash(initial_password),
            area,
            must_change_password=True,
            modules=modules,
            email=email or None,
        )
    except IntegrityError:
        flash("Ya existe una cuenta con esa cédula o correo.", "error")
        return redirect(url_for("manage_users", buscar=user_search))

    role_names = {
        "admin": "administrador",
        "th": "Talento Humano",
        "employee": "empleado",
        "payroll": "Nómina",
    }
    flash(f"Cuenta de {role_names[role]} creada.", "success")
    return redirect(url_for("manage_users", buscar=user_search))


@app.post("/admin/usuarios/<int:user_id>/modulos")
@admin_required
def update_user_access(user_id: int):
    user_search = request.form.get("user_search", "").strip()[:120]
    modules = set(request.form.getlist("modules"))
    if not modules:
        flash("Seleccione al menos un módulo.", "error")
        return redirect(url_for("manage_users", buscar=user_search))
    if not modules.issubset({"employee", "th", "payroll", "admin"}):
        flash("Seleccione módulos válidos.", "error")
        return redirect(url_for("manage_users", buscar=user_search))
    with connection_scope() as connection:
        exists = connection.execute(
            "SELECT email FROM users WHERE id = ?", (user_id,)
        ).fetchone()
        current_modules = {
            row["module"]
            for row in connection.execute(
                "SELECT module FROM user_module_permissions WHERE user_id = ?",
                (user_id,),
            ).fetchall()
        }
    if exists is None:
        abort(404)
    if INTERNAL_LOGIN_MODULES.intersection(modules) and not exists["email"]:
        flash(
            "Asigne primero un correo corporativo antes de habilitar módulos internos.",
            "error",
        )
        return redirect(url_for("manage_users", buscar=user_search))
    needs_temporary_password = (
        bool(INTERNAL_LOGIN_MODULES.intersection(modules))
        and not INTERNAL_LOGIN_MODULES.intersection(current_modules)
    )
    initial_password = request.form.get("initial_password", "")
    if needs_temporary_password and (
        len(initial_password) < 6 or len(initial_password) > 128
    ):
        flash(
            "Defina una contraseña temporal de entre 6 y 128 caracteres para habilitar el acceso interno.",
            "error",
        )
        return redirect(url_for("manage_users", buscar=user_search))
    if needs_temporary_password:
        update_user_password(
            user_id,
            generate_password_hash(initial_password),
            must_change_password=True,
        )
    update_user_modules(user_id, modules)
    flash("Permisos de módulos actualizados.", "success")
    return redirect(url_for("manage_users", buscar=user_search))


@app.post("/admin/usuarios/<int:user_id>/correo")
@admin_required
def update_user_login_email(user_id: int):
    user_search = request.form.get("user_search", "").strip()[:120]
    email = request.form.get("email", "").strip().lower()
    initial_password = request.form.get("initial_password", "")
    with connection_scope() as connection:
        row = connection.execute(
            "SELECT id, email FROM users WHERE id = ?", (user_id,)
        ).fetchone()
        modules = {
            module_row["module"]
            for module_row in connection.execute(
                "SELECT module FROM user_module_permissions WHERE user_id = ?",
                (user_id,),
            ).fetchall()
        }
    if row is None:
        abort(404)
    if email and (len(email) > 254 or not EMAIL_PATTERN.fullmatch(email)):
        flash("Ingrese un correo corporativo válido.", "error")
        return redirect(url_for("manage_users", buscar=user_search))
    if INTERNAL_LOGIN_MODULES.intersection(modules) and not email:
        flash(
            "No puede quitar el correo mientras la cuenta tenga módulos internos.",
            "error",
        )
        return redirect(url_for("manage_users", buscar=user_search))
    if INTERNAL_LOGIN_MODULES.intersection(modules) and (
        len(initial_password) < 6 or len(initial_password) > 128
    ):
        flash(
            "Defina una contraseña temporal de entre 6 y 128 caracteres para esta cuenta interna.",
            "error",
        )
        return redirect(url_for("manage_users", buscar=user_search))
    try:
        update_user_email(user_id, email or None)
    except IntegrityError:
        flash("Ese correo ya está asignado a otra cuenta.", "error")
        return redirect(url_for("manage_users", buscar=user_search))
    if INTERNAL_LOGIN_MODULES.intersection(modules):
        update_user_password(
            user_id,
            generate_password_hash(initial_password),
            must_change_password=True,
        )
    flash("Correo de acceso actualizado.", "success")
    return redirect(url_for("manage_users", buscar=user_search))


@app.post("/admin/usuarios/<int:user_id>/contrasena")
@admin_required
def reset_user_password(user_id: int):
    user_search = request.form.get("user_search", "").strip()[:120]
    with connection_scope() as connection:
        exists = connection.execute(
            "SELECT 1 FROM users WHERE id = ?", (user_id,)
        ).fetchone()
    if exists is None:
        abort(404)

    new_password = request.form.get("new_password", "")
    confirmation = request.form.get("confirm_password", "")
    if len(new_password) < 6:
        flash("La contraseña debe tener al menos 6 caracteres.", "error")
        return redirect(url_for("manage_users", buscar=user_search))
    if len(new_password) > 128:
        flash("La contraseña no puede superar 128 caracteres.", "error")
        return redirect(url_for("manage_users", buscar=user_search))
    if new_password != confirmation:
        flash("Las contraseñas no coinciden.", "error")
        return redirect(url_for("manage_users", buscar=user_search))

    update_user_password(
        user_id,
        generate_password_hash(new_password),
        must_change_password=True,
    )
    flash(
        "Contraseña actualizada. El usuario deberá cambiarla al iniciar sesión.",
        "success",
    )
    return redirect(url_for("manage_users", buscar=user_search))


@app.post("/admin/usuarios/<int:user_id>/jefatura")
@admin_required
def update_area_manager_access(user_id: int):
    user_search = request.form.get("user_search", "").strip()[:120]
    areas = set(request.form.getlist("areas"))
    with connection_scope() as connection:
        exists = connection.execute(
            "SELECT 1 FROM users WHERE id = ?", (user_id,)
        ).fetchone()
        valid_areas = {
            row["area"]
            for row in connection.execute(
                "SELECT DISTINCT area FROM users WHERE trim(area) <> ''"
            ).fetchall()
        }
    if exists is None:
        abort(404)
    if not areas.issubset(valid_areas):
        flash("Seleccione áreas válidas para la jefatura.", "error")
        return redirect(url_for("manage_users", buscar=user_search))
    update_area_manager_areas(user_id, areas)
    flash("Asignación de áreas como jefe actualizada.", "success")
    return redirect(url_for("manage_users", buscar=user_search))


@app.post("/admin/usuarios/<int:user_id>/desactivar")
@admin_required
def deactivate_user(user_id: int):
    user_search = request.form.get("user_search", "").strip()[:120]
    if user_id == g.user["id"]:
        flash("No puede desactivar su propia cuenta.", "error")
        return redirect(url_for("manage_users", buscar=user_search))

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
                return redirect(url_for("manage_users", buscar=user_search))
        connection.execute(
            "UPDATE users SET active = 0 WHERE id = ?", (user_id,)
        )

    flash("Cuenta desactivada.", "success")
    return redirect(url_for("manage_users", buscar=user_search))


@app.post("/admin/usuarios/<int:user_id>/activar")
@admin_required
def activate_user(user_id: int):
    user_search = request.form.get("user_search", "").strip()[:120]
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
            return redirect(url_for("manage_users", buscar=user_search))

    flash("Cuenta reactivada.", "success")
    return redirect(url_for("manage_users", buscar=user_search))
