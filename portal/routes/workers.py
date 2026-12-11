from datetime import date

from flask import abort, flash, g, redirect, render_template, request, url_for
from werkzeug.security import generate_password_hash

from portal.application import (
    CEDULA_PATTERN,
    EMAIL_PATTERN,
    INTERNAL_LOGIN_MODULES,
    app,
    login_required,
    role_required,
)
from portal_db import IntegrityError, connection_scope, create_user, get_user_modules


WORKER_COLUMNS = (
    "cedula",
    "nombre",
    "cargo",
    "area",
    "fecha_ingreso",
    "estado",
    "telefono",
    "correo",
    "eps",
    "entidad_pension",
    "entidad_cesantias",
)


def _worker_form_values() -> dict[str, str] | None:
    values = {
        column: request.form.get(column, "").strip()
        for column in WORKER_COLUMNS
    }
    values["correo"] = values["correo"].lower()

    if not CEDULA_PATTERN.fullmatch(values["cedula"]):
        flash("La cédula debe contener entre 4 y 20 dígitos.", "error")
        return None
    if not values["nombre"] or len(values["nombre"]) > 120:
        flash("Ingrese el nombre completo (máximo 120 caracteres).", "error")
        return None
    if values["fecha_ingreso"]:
        try:
            date.fromisoformat(values["fecha_ingreso"])
        except ValueError:
            flash("Ingrese una fecha de ingreso válida.", "error")
            return None
    if values["estado"] not in {"activo", "inactivo"}:
        flash("Seleccione un estado válido.", "error")
        return None
    if values["correo"] and (
        len(values["correo"]) > 254
        or not EMAIL_PATTERN.fullmatch(values["correo"])
    ):
        flash("Ingrese un correo válido.", "error")
        return None

    field_limits = {
        "cargo": ("El cargo", 120),
        "area": ("El área", 100),
        "telefono": ("El teléfono", 30),
        "eps": ("La EPS", 120),
        "entidad_pension": ("La entidad de pensión", 120),
        "entidad_cesantias": ("La entidad de cesantías", 120),
    }
    for field, (label, max_length) in field_limits.items():
        if len(values[field]) > max_length:
            flash(f"{label} no puede superar {max_length} caracteres.", "error")
            return None

    return values


def _render_worker_form(worker: dict[str, str], editing: bool):
    return render_template(
        "workers/form.html",
        worker=worker,
        editing=editing,
    )


@app.get("/trabajadores")
@login_required
@role_required("admin", "th")
def workers_index():
    search = request.args.get("buscar", "").strip()[:120]
    with connection_scope() as connection:
        if search:
            pattern = f"%{search}%"
            workers = connection.execute(
                """
                SELECT id, cedula, nombre, cargo, area, fecha_ingreso,
                       CASE WHEN active = 1 THEN 'activo' ELSE 'inactivo' END
                           AS estado,
                       telefono, email AS correo, eps, entidad_pension,
                       entidad_cesantias
                FROM users
                WHERE cedula LIKE ?
                   OR lower(nombre) LIKE lower(?)
                   OR lower(cargo) LIKE lower(?)
                   OR lower(area) LIKE lower(?)
                ORDER BY nombre, cedula
                """,
                (pattern, pattern, pattern, pattern),
            ).fetchall()
        else:
            workers = connection.execute(
                """
                SELECT id, cedula, nombre, cargo, area, fecha_ingreso,
                       CASE WHEN active = 1 THEN 'activo' ELSE 'inactivo' END
                           AS estado,
                       telefono, email AS correo, eps, entidad_pension,
                       entidad_cesantias
                FROM users
                ORDER BY nombre, cedula
                """
            ).fetchall()

    return render_template(
        "workers/list.html",
        workers=workers,
        search=search,
    )


@app.route("/trabajadores/nuevo", methods=["GET", "POST"])
@login_required
@role_required("admin", "th")
def workers_create():
    if request.method == "GET":
        return _render_worker_form(
            {
                **{column: "" for column in WORKER_COLUMNS},
                "estado": "activo",
            },
            editing=False,
        )

    worker = _worker_form_values()
    if worker is None:
        values = {
            column: request.form.get(column, "").strip()
            for column in WORKER_COLUMNS
        }
        return _render_worker_form(values, editing=False), 400

    try:
        create_user(
            cedula=worker["cedula"],
            nombre=worker["nombre"],
            role="employee",
            password_hash=generate_password_hash(worker["cedula"][-4:]),
            area=worker["area"],
            must_change_password=True,
            modules={"employee"},
            email=worker["correo"] or None,
            cargo=worker["cargo"],
            fecha_ingreso=worker["fecha_ingreso"],
            telefono=worker["telefono"],
            eps=worker["eps"],
            entidad_pension=worker["entidad_pension"],
            entidad_cesantias=worker["entidad_cesantias"],
            active=worker["estado"] == "activo",
        )
    except IntegrityError:
        flash("Ya existe una cuenta con esa cédula o correo.", "error")
        return _render_worker_form(worker, editing=False), 409

    flash(
        "Trabajador y cuenta de empleado registrados. La contraseña temporal son los últimos cuatro dígitos de la cédula.",
        "success",
    )
    return redirect(url_for("workers_index"))


@app.route("/trabajadores/<int:worker_id>/editar", methods=["GET", "POST"])
@login_required
@role_required("admin", "th")
def workers_edit(worker_id: int):
    with connection_scope() as connection:
        existing_worker = connection.execute(
            """
            SELECT id, cedula, nombre, role, active, cargo, area, fecha_ingreso,
                   CASE WHEN active = 1 THEN 'activo' ELSE 'inactivo' END
                       AS estado,
                   telefono, email AS correo, eps, entidad_pension,
                   entidad_cesantias
            FROM users WHERE id = ?
            """,
            (worker_id,),
        ).fetchone()
    if existing_worker is None:
        abort(404)

    if request.method == "GET":
        return _render_worker_form(existing_worker, editing=True)

    worker = _worker_form_values()
    if worker is None:
        values = {
            column: request.form.get(column, "").strip()
            for column in WORKER_COLUMNS
        }
        return _render_worker_form(values, editing=True), 400

    user_modules = set(get_user_modules(worker_id))
    if INTERNAL_LOGIN_MODULES.intersection(user_modules) and (
        worker["correo"] != (existing_worker["correo"] or "").lower()
    ):
        flash(
            "Para cambiar el correo de una cuenta interna, use Usuarios del portal y defina una nueva contraseña temporal.",
            "error",
        )
        return _render_worker_form(worker, editing=True), 400

    deactivating = (
        worker["estado"] == "inactivo" and bool(existing_worker["active"])
    )
    if deactivating and worker_id == g.user["id"]:
        flash("No puede desactivar su propia cuenta.", "error")
        return _render_worker_form(worker, editing=True), 400

    try:
        with connection_scope() as connection:
            if deactivating and "admin" in user_modules:
                active_admins = connection.execute(
                    """
                    SELECT COUNT(DISTINCT users.id)
                    FROM users
                    JOIN user_module_permissions
                      ON user_module_permissions.user_id = users.id
                    WHERE users.active = 1
                      AND user_module_permissions.module = 'admin'
                    """
                ).fetchone()[0]
                if active_admins <= 1:
                    flash(
                        "Debe quedar al menos una cuenta administradora activa.",
                        "error",
                    )
                    return _render_worker_form(worker, editing=True), 400
            connection.execute(
                """
                UPDATE users
                SET cedula = ?, nombre = ?, cargo = ?, area = ?,
                    fecha_ingreso = ?, active = ?, telefono = ?, email = ?,
                    eps = ?, entidad_pension = ?, entidad_cesantias = ?
                WHERE id = ?
                """,
                (
                    worker["cedula"],
                    worker["nombre"],
                    worker["cargo"],
                    worker["area"],
                    worker["fecha_ingreso"],
                    int(worker["estado"] == "activo"),
                    worker["telefono"],
                    worker["correo"] or None,
                    worker["eps"],
                    worker["entidad_pension"],
                    worker["entidad_cesantias"],
                    worker_id,
                ),
            )
    except IntegrityError:
        flash("Ya existe otra cuenta con esa cédula o correo.", "error")
        return _render_worker_form(worker, editing=True), 409

    flash("Información del trabajador actualizada.", "success")
    return redirect(url_for("workers_index"))
