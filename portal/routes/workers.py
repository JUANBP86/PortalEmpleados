from datetime import date
from pathlib import Path

from flask import (
    abort,
    flash,
    g,
    redirect,
    render_template,
    request,
    send_file,
    url_for,
)
from werkzeug.security import generate_password_hash

from portal.security import login_required, role_required
from portal.settings import (
    CEDULA_PATTERN,
    EMAIL_PATTERN,
    WORKER_DOCUMENTS_DIRECTORY,
    app,
)
from portal.storage import valid_support_file
from portal_db import (
    DatabaseError,
    IntegrityError,
    connection_scope,
    create_user,
    get_user_modules,
)


WORKER_COLUMNS = (
    "cedula",
    "nombre",
    "cargo",
    "area",
    "fecha_ingreso",
    "tipo_contrato",
    "fecha_vencimiento_contrato",
    "salario",
    "estado",
    "telefono",
    "correo",
    "eps",
    "entidad_pension",
    "entidad_cesantias",
)
CONTRACT_TYPES = (
    "Término fijo",
    "Término indefinido",
    "Obra o labor",
    "Prestación de servicios",
    "Aprendizaje",
    "Ocasional o transitorio",
    "Otro",
)
WORKER_DOCUMENT_FOLDERS = (
    ("pre_ingreso", "1. PRE-INGRESO", False),
    ("vinculacion", "2. VINCULACIÓN", False),
    ("capacitacion_formacion", "3. CAPACITACIÓN Y FORMACIÓN", False),
    ("dotacion_epp", "4. DOTACIÓN Y EPP", False),
    ("disciplinarios", "5. ASPECTOS DISCIPLINARIOS", False),
    ("vacaciones", "6. VACACIONES", False),
    ("prestamos", "7. PRÉSTAMOS", False),
    ("evaluaciones_desempeno", "8. EVALUACIONES DE DESEMPEÑO", False),
    ("peticiones_solicitudes", "9. PETICIONES O SOLICITUDES", False),
    ("ausentismo", "10. AUSENTISMO", False),
    ("otros_examenes_medicos", "11. OTROS EXÁMENES MÉDICOS", True),
    ("retiro", "12. RETIRO", False),
    ("otros", "13. OTROS", False),
)
WORKER_DOCUMENT_FOLDER_MAP = {
    key: {"name": name, "restricted": restricted}
    for key, name, restricted in WORKER_DOCUMENT_FOLDERS
}
DOCUMENT_CONTENT_TYPES = {
    ".pdf": "application/pdf",
    ".jpg": "image/jpeg",
    ".jpeg": "image/jpeg",
    ".png": "image/png",
}
CONTRACT_EXPIRATION_WARNING_DAYS = 15


def _contract_expiration_warning_days(
    expiration_date: str | None,
    worker_is_active: bool,
) -> int | None:
    if not worker_is_active or not expiration_date:
        return None

    days_until_expiration = (date.fromisoformat(expiration_date) - date.today()).days
    if 0 <= days_until_expiration <= CONTRACT_EXPIRATION_WARNING_DAYS:
        return days_until_expiration
    return None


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
    hire_date = None
    if values["fecha_ingreso"]:
        try:
            hire_date = date.fromisoformat(values["fecha_ingreso"])
        except ValueError:
            flash("Ingrese una fecha de ingreso válida.", "error")
            return None
    contract_expiration = None
    if values["fecha_vencimiento_contrato"]:
        try:
            contract_expiration = date.fromisoformat(
                values["fecha_vencimiento_contrato"]
            )
        except ValueError:
            flash("Ingrese una fecha de vencimiento válida.", "error")
            return None
    if (
        hire_date is not None
        and contract_expiration is not None
        and contract_expiration < hire_date
    ):
        flash(
            "La fecha de vencimiento no puede ser anterior a la fecha de ingreso.",
            "error",
        )
        return None
    if values["salario"]:
        try:
            salary = int(values["salario"])
        except ValueError:
            flash("Ingrese el salario mensual como un número entero en COP.", "error")
            return None
        if salary < 0:
            flash("El salario mensual no puede ser negativo.", "error")
            return None
    if values["estado"] not in {"activo", "inactivo"}:
        flash("Seleccione un estado válido.", "error")
        return None
    if values["tipo_contrato"] not in CONTRACT_TYPES:
        flash("Seleccione un tipo de contrato válido.", "error")
        return None
    if values["correo"] and (
        len(values["correo"]) > 254
        or not EMAIL_PATTERN.fullmatch(values["correo"])
    ):
        flash("Ingrese un correo personal válido.", "error")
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
        contract_types=CONTRACT_TYPES,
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
                       tipo_contrato, fecha_vencimiento_contrato, salario,
                       CASE WHEN active = 1 THEN 'activo' ELSE 'inactivo' END
                           AS estado,
                       telefono, correo_personal AS correo, eps, entidad_pension,
                       entidad_cesantias
                FROM users
                WHERE cedula LIKE ?
                   OR lower(nombre) LIKE lower(?)
                   OR lower(cargo) LIKE lower(?)
                   OR lower(area) LIKE lower(?)
                   OR lower(coalesce(correo_personal, '')) LIKE lower(?)
                ORDER BY nombre, cedula
                """,
                (pattern, pattern, pattern, pattern, pattern),
            ).fetchall()
        else:
            workers = connection.execute(
                """
                SELECT id, cedula, nombre, cargo, area, fecha_ingreso,
                       tipo_contrato, fecha_vencimiento_contrato, salario,
                       CASE WHEN active = 1 THEN 'activo' ELSE 'inactivo' END
                           AS estado,
                       telefono, correo_personal AS correo, eps, entidad_pension,
                       entidad_cesantias
                FROM users
                ORDER BY nombre, cedula
                """
            ).fetchall()

    expiration_warnings = {}
    for worker in workers:
        warning_days = _contract_expiration_warning_days(
            worker["fecha_vencimiento_contrato"],
            worker["estado"] == "activo",
        )
        if warning_days is not None:
            expiration_warnings[worker["id"]] = warning_days

    return render_template(
        "workers/list.html",
        workers=workers,
        search=search,
        expiration_warnings=expiration_warnings,
        contract_warning_days=CONTRACT_EXPIRATION_WARNING_DAYS,
    )


@app.get("/trabajadores/<int:worker_id>")
@login_required
@role_required("admin", "th")
def workers_detail(worker_id: int):
    with connection_scope() as connection:
        worker = connection.execute(
            """
            SELECT id, cedula, nombre, role, active, cargo, area, fecha_ingreso,
                   tipo_contrato, fecha_vencimiento_contrato, salario,
                   CASE WHEN active = 1 THEN 'activo' ELSE 'inactivo' END
                       AS estado,
                   telefono, correo_personal AS correo, eps, entidad_pension,
                   entidad_cesantias
            FROM users WHERE id = ?
            """,
            (worker_id,),
        ).fetchone()
        if worker is None:
            abort(404)
        worker_documents = connection.execute(
            """
            SELECT id, folder_key, original_name, file_size, uploaded_at
            FROM worker_documents
            WHERE worker_id = ?
            ORDER BY uploaded_at DESC, id DESC
            """,
            (worker_id,),
        ).fetchall()

    name_parts = worker["nombre"].split()
    worker_initials = "".join(part[0] for part in name_parts[:2]).upper()
    role_labels = {
        "admin": "Administrador",
        "th": "Talento Humano",
        "employee": "Empleado",
        "payroll": "Nómina",
    }
    documents_by_folder = {
        key: [] for key, _, _ in WORKER_DOCUMENT_FOLDERS
    }
    for document in worker_documents:
        if document["folder_key"] in documents_by_folder:
            documents_by_folder[document["folder_key"]].append(document)
    document_folders = [
        {
            "key": key,
            "name": name,
            "restricted": restricted,
            "documents": documents_by_folder[key],
        }
        for key, name, restricted in WORKER_DOCUMENT_FOLDERS
    ]
    return render_template(
        "workers/detail.html",
        worker=worker,
        worker_initials=worker_initials,
        role_label=role_labels[worker["role"]],
        expiration_warning_days=_contract_expiration_warning_days(
            worker["fecha_vencimiento_contrato"],
            worker["estado"] == "activo",
        ),
        document_folders=document_folders,
    )


@app.post("/trabajadores/<int:worker_id>/documentos")
@login_required
@role_required("admin", "th")
def worker_document_upload(worker_id: int):
    folder_key = request.form.get("folder_key", "")
    folder = WORKER_DOCUMENT_FOLDER_MAP.get(folder_key)
    if folder is None:
        abort(400, description="Seleccione una carpeta válida.")
    if folder["restricted"] and g.active_module not in {"admin", "th"}:
        abort(403)

    with connection_scope() as connection:
        worker_exists = connection.execute(
            "SELECT 1 FROM users WHERE id = ?", (worker_id,)
        ).fetchone()
    if worker_exists is None:
        abort(404)

    upload = request.files.get("document")
    if upload is None or not upload.filename:
        flash("Seleccione un archivo para cargar.", "error")
        return redirect(url_for("workers_detail", worker_id=worker_id))

    original_name = Path(upload.filename.replace("\\", "/")).name
    if (
        not original_name
        or any(ord(character) < 32 for character in original_name)
    ):
        flash("El nombre del archivo no es válido.", "error")
        return redirect(url_for("workers_detail", worker_id=worker_id))
    original_name = original_name[:255]

    upload_directory = (
        WORKER_DOCUMENTS_DIRECTORY / str(worker_id) / folder_key
    ).resolve()
    try:
        saved_document = valid_support_file(upload, upload_directory)
    except OSError:
        app.logger.exception(
            "No se pudo guardar un documento del trabajador %s en el almacenamiento configurado",
            worker_id,
        )
        flash(
            "No se pudo guardar el documento. Revise la ruta de almacenamiento y sus permisos.",
            "error",
        )
        return redirect(url_for("workers_detail", worker_id=worker_id))
    if saved_document is None:
        flash(
            "El archivo debe ser un PDF, JPG o PNG válido y no superar 9 MB.",
            "error",
        )
        return redirect(url_for("workers_detail", worker_id=worker_id))

    _, saved_path_value = saved_document
    saved_path = Path(saved_path_value)
    storage_key = f"{worker_id}/{folder_key}/{saved_path.name}"
    try:
        file_size = saved_path.stat().st_size
    except OSError:
        try:
            saved_path.unlink(missing_ok=True)
        except OSError:
            app.logger.exception(
                "No se pudo limpiar el documento del trabajador %s",
                worker_id,
            )
        app.logger.exception(
            "No se pudo consultar el tamaño del documento del trabajador %s",
            worker_id,
        )
        flash(
            "No se pudo verificar el documento guardado. Revise el almacenamiento.",
            "error",
        )
        return redirect(url_for("workers_detail", worker_id=worker_id))
    try:
        with connection_scope() as connection:
            connection.execute(
                """
                INSERT INTO worker_documents
                    (worker_id, folder_key, original_name, storage_key,
                     file_size, uploaded_by_id)
                VALUES (?, ?, ?, ?, ?, ?)
                """,
                (
                    worker_id,
                    folder_key,
                    original_name,
                    storage_key,
                    file_size,
                    g.user["id"],
                ),
            )
    except DatabaseError:
        try:
            saved_path.unlink(missing_ok=True)
        except OSError:
            app.logger.exception(
                "No se pudo retirar el archivo huérfano del trabajador %s",
                worker_id,
            )
        app.logger.exception(
            "No se pudo registrar un documento del trabajador %s",
            worker_id,
        )
        flash(
            "No fue posible registrar el documento. Intente de nuevo.",
            "error",
        )
        return redirect(url_for("workers_detail", worker_id=worker_id))

    flash("Documento cargado en su carpeta.", "success")
    return redirect(url_for("workers_detail", worker_id=worker_id))


@app.get(
    "/trabajadores/<int:worker_id>/documentos/<int:document_id>"
)
@login_required
@role_required("admin", "th")
def worker_document_download(worker_id: int, document_id: int):
    with connection_scope() as connection:
        document = connection.execute(
            """
            SELECT folder_key, original_name, storage_key
            FROM worker_documents
            WHERE id = ? AND worker_id = ?
            """,
            (document_id, worker_id),
        ).fetchone()
    if document is None:
        abort(404)

    folder = WORKER_DOCUMENT_FOLDER_MAP.get(document["folder_key"])
    if folder is None:
        abort(404)
    if folder["restricted"] and g.active_module not in {"admin", "th"}:
        abort(403)

    storage_root = WORKER_DOCUMENTS_DIRECTORY.resolve()
    document_path = (storage_root / document["storage_key"]).resolve()
    try:
        document_path.relative_to(storage_root)
    except ValueError:
        app.logger.error(
            "Ruta de almacenamiento inválida para documento %s",
            document_id,
        )
        abort(404)
    if not document_path.is_file():
        app.logger.error(
            "Documento %s no encontrado en el almacenamiento configurado",
            document_id,
        )
        abort(404)

    mimetype = DOCUMENT_CONTENT_TYPES.get(document_path.suffix.lower())
    if mimetype is None:
        app.logger.error("Formato inválido para documento %s", document_id)
        abort(404)
    response = send_file(
        document_path,
        as_attachment=True,
        download_name=document["original_name"],
        mimetype=mimetype,
    )
    response.headers["Cache-Control"] = "private, no-store"
    response.headers["Pragma"] = "no-cache"
    return response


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
            correo_personal=worker["correo"] or None,
            cargo=worker["cargo"],
            fecha_ingreso=worker["fecha_ingreso"],
            tipo_contrato=worker["tipo_contrato"],
            fecha_vencimiento_contrato=worker[
                "fecha_vencimiento_contrato"
            ],
            salario=int(worker["salario"]) if worker["salario"] else None,
            telefono=worker["telefono"],
            eps=worker["eps"],
            entidad_pension=worker["entidad_pension"],
            entidad_cesantias=worker["entidad_cesantias"],
            active=worker["estado"] == "activo",
        )
    except IntegrityError:
        flash("Ya existe una cuenta con esa cédula.", "error")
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
                   tipo_contrato, fecha_vencimiento_contrato, salario,
                   CASE WHEN active = 1 THEN 'activo' ELSE 'inactivo' END
                       AS estado,
                   telefono, correo_personal AS correo, eps, entidad_pension,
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
                    fecha_ingreso = ?, tipo_contrato = ?,
                    fecha_vencimiento_contrato = ?, salario = ?, active = ?,
                    telefono = ?, correo_personal = ?,
                    eps = ?, entidad_pension = ?, entidad_cesantias = ?
                WHERE id = ?
                """,
                (
                    worker["cedula"],
                    worker["nombre"],
                    worker["cargo"],
                    worker["area"],
                    worker["fecha_ingreso"],
                    worker["tipo_contrato"],
                    worker["fecha_vencimiento_contrato"],
                    int(worker["salario"]) if worker["salario"] else None,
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
        flash("Ya existe otra cuenta con esa cédula.", "error")
        return _render_worker_form(worker, editing=True), 409

    flash("Información del trabajador actualizada.", "success")
    return redirect(url_for("workers_index"))
