import argparse
import os
from getpass import getpass

from werkzeug.security import generate_password_hash
from waitress import serve

from portal.settings import (
    CEDULA_PATTERN,
    EMAIL_PATTERN,
    INTERNAL_LOGIN_MODULES,
    app,
)
from portal_db import (
    IntegrityError,
    connection_scope,
    create_user,
    get_user_by_cedula,
    get_user_modules,
    update_user_email,
    update_user_password,
)


def create_initial_admin() -> None:
    cedula = input("Cédula del administrador: ").strip()
    nombre = input("Nombre del administrador: ").strip()
    email = input("Correo corporativo del administrador: ").strip().lower()
    if not CEDULA_PATTERN.fullmatch(cedula):
        raise SystemExit("La cédula debe contener entre 4 y 20 dígitos.")
    if not nombre or len(nombre) > 120:
        raise SystemExit("Ingrese un nombre válido (máximo 120 caracteres).")
    if not EMAIL_PATTERN.fullmatch(email):
        raise SystemExit("Ingrese un correo corporativo válido.")

    password = getpass("Contraseña temporal (mínimo 6 caracteres): ")
    confirmation = getpass("Confirme la contraseña: ")
    if len(password) < 6:
        raise SystemExit(
            "La contraseña temporal debe tener al menos 6 caracteres."
        )
    if password != confirmation:
        raise SystemExit("Las contraseñas no coinciden.")

    try:
        create_user(
            cedula,
            nombre,
            "admin",
            generate_password_hash(password),
            must_change_password=True,
            email=email,
        )
    except IntegrityError as error:
        raise SystemExit(
            "Ya existe una cuenta con esa cédula o correo."
        ) from error
    print("Cuenta administradora creada.")


def configure_internal_login() -> None:
    cedula = input("Cédula de la cuenta interna: ").strip()
    user = get_user_by_cedula(cedula)
    if user is None:
        raise SystemExit("No existe una cuenta con esa cédula.")
    if not INTERNAL_LOGIN_MODULES.intersection(get_user_modules(user["id"])):
        raise SystemExit("La cuenta no tiene acceso a módulos internos.")

    email = input("Correo corporativo: ").strip().lower()
    if len(email) > 254 or not EMAIL_PATTERN.fullmatch(email):
        raise SystemExit("Ingrese un correo corporativo válido.")
    password = getpass("Contraseña temporal (mínimo 6 caracteres): ")
    confirmation = getpass("Confirme la contraseña: ")
    if len(password) < 6 or len(password) > 128:
        raise SystemExit("La contraseña temporal debe tener entre 6 y 128 caracteres.")
    if password != confirmation:
        raise SystemExit("Las contraseñas no coinciden.")
    try:
        update_user_email(user["id"], email)
    except IntegrityError as error:
        raise SystemExit("Ese correo ya está asignado a otra cuenta.") from error
    update_user_password(
        user["id"],
        generate_password_hash(password),
        must_change_password=True,
    )
    print("Acceso interno actualizado. Se solicitará cambiar la contraseña al ingresar.")


def promote_existing_admin() -> None:
    cedula = input("Cédula de la cuenta que será administradora: ").strip()
    if not CEDULA_PATTERN.fullmatch(cedula):
        raise SystemExit("La cédula debe contener entre 4 y 20 dígitos.")
    user = get_user_by_cedula(cedula)
    if user is None:
        raise SystemExit("No existe una cuenta con esa cédula.")
    if not user["active"]:
        raise SystemExit("La cuenta está inactiva. No se modificó.")

    email = input("Correo corporativo del administrador: ").strip().lower()
    if len(email) > 254 or not EMAIL_PATTERN.fullmatch(email):
        raise SystemExit("Ingrese un correo corporativo válido.")
    password = getpass("Contraseña temporal (mínimo 6 caracteres): ")
    confirmation = getpass("Confirme la contraseña: ")
    if len(password) < 6 or len(password) > 128:
        raise SystemExit("La contraseña temporal debe tener entre 6 y 128 caracteres.")
    if password != confirmation:
        raise SystemExit("Las contraseñas no coinciden.")

    modules = set(get_user_modules(user["id"]))
    modules.add("admin")
    try:
        with connection_scope() as connection:
            connection.execute(
                """
                UPDATE users
                SET role = 'admin', email = ?, password_hash = ?,
                    must_change_password = 1
                WHERE id = ?
                """,
                (email, generate_password_hash(password), user["id"]),
            )
            connection.execute(
                "DELETE FROM user_module_permissions WHERE user_id = ?",
                (user["id"],),
            )
            connection.executemany(
                """
                INSERT INTO user_module_permissions (user_id, module)
                VALUES (?, ?)
                """,
                [(user["id"], module) for module in sorted(modules)],
            )
    except IntegrityError as error:
        raise SystemExit(
            "Ese correo ya está asignado a otra cuenta. No se modificó el usuario."
        ) from error
    print(
        "Cuenta actualizada como administradora. Se solicitará cambiar la contraseña al ingresar."
    )


def run_command_line(server=serve) -> None:
    parser = argparse.ArgumentParser(description="Portal interno de Talento Humano")
    parser.add_argument(
        "command",
        nargs="?",
        choices=[
            "crear-admin",
            "configurar-acceso-interno",
            "promover-admin-existente",
        ],
        help="Crear o configurar una cuenta administradora",
    )
    args = parser.parse_args()
    if args.command == "crear-admin":
        create_initial_admin()
        return
    if args.command == "configurar-acceso-interno":
        configure_internal_login()
        return
    if args.command == "promover-admin-existente":
        promote_existing_admin()
        return

    port = int(os.environ.get("PORTAL_PORT", "8510"))
    host = os.environ.get("PORTAL_HOST", "0.0.0.0")
    server(app, host=host, port=port)
