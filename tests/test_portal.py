import os
import sqlite3
import tempfile
import unittest
from datetime import date, timedelta
from io import BytesIO
from pathlib import Path
from unittest.mock import patch

_temporary_directory = tempfile.TemporaryDirectory()
os.environ["PORTAL_SECRET_KEY"] = "test-secret-key-" * 5
os.environ["PORTAL_DB_PATH"] = str(
    Path(_temporary_directory.name) / "portal-test.db"
)
os.environ["PORTAL_DATABASE_URL"] = ""
os.environ["PORTAL_SUPPORTS_DIR"] = str(
    Path(_temporary_directory.name) / "supports"
)
os.environ["PORTAL_INCAPACITY_SUPPORTS_DIR"] = str(
    Path(_temporary_directory.name) / "incapacity-supports"
)
os.environ["PORTAL_EMPLOYEE_REQUEST_DOCUMENTS_DIR"] = str(
    Path(_temporary_directory.name) / "employee-request-documents"
)
os.environ["PORTAL_WORKER_DOCUMENTS_DIR"] = str(
    Path(_temporary_directory.name) / "worker-documents"
)
os.environ["SALIDAS_URL"] = "https://salidas.example.test/salidas"
os.environ["CAPACITACION_URL"] = "javascript:alert(1)"

import app as portal
import portal.application as portal_application
import portal_db
from portal_db import (
    connection_scope,
    create_incapacity_request,
    create_employee_service_request,
    create_permission_request,
    create_user,
    get_user_modules,
    update_area_manager_areas,
)
from werkzeug.security import check_password_hash, generate_password_hash


class PortalTestCase(unittest.TestCase):
    def setUp(self):
        portal.app.config.update(
            TESTING=True,
            WTF_CSRF_ENABLED=False,
            EMPLOYEE_ONLY_MODE=False,
        )
        with connection_scope() as connection:
            connection.execute("DELETE FROM employee_service_requests")
            connection.execute("DELETE FROM incapacity_requests")
            connection.execute("DELETE FROM permission_requests")
            connection.execute("DELETE FROM login_attempts")
            connection.execute("DELETE FROM users")
        self.client = portal.app.test_client()

    def test_server_uses_configured_host_and_port(self):
        with patch.object(portal_application, "serve") as serve, patch.dict(
            os.environ,
            {"PORTAL_HOST": "127.0.0.1", "PORTAL_PORT": "8511"},
        ), patch("sys.argv", ["app.py"]):
            portal.main()

        serve.assert_called_once_with(
            portal.app, host="127.0.0.1", port=8511
        )

    def test_legacy_worker_records_merge_into_matching_users(self):
        create_user(
            "1234567890",
            "Trabajador existente",
            "employee",
            generate_password_hash("7890"),
        )
        with connection_scope() as connection:
            connection.execute(
                """
                CREATE TABLE workers (
                    id INTEGER PRIMARY KEY,
                    cedula TEXT NOT NULL UNIQUE,
                    nombre TEXT NOT NULL,
                    cargo TEXT NOT NULL DEFAULT '',
                    area TEXT NOT NULL DEFAULT '',
                    fecha_ingreso TEXT NOT NULL DEFAULT '',
                    estado TEXT NOT NULL DEFAULT 'activo',
                    telefono TEXT NOT NULL DEFAULT '',
                    correo TEXT NOT NULL DEFAULT '',
                    eps TEXT NOT NULL DEFAULT '',
                    entidad_pension TEXT NOT NULL DEFAULT '',
                    entidad_cesantias TEXT NOT NULL DEFAULT '',
                    created_at TEXT NOT NULL DEFAULT CURRENT_TIMESTAMP
                )
                """
            )
            connection.execute(
                """
                INSERT INTO workers (
                    cedula, nombre, cargo, area, fecha_ingreso, estado, telefono,
                    correo, eps, entidad_pension, entidad_cesantias
                )
                VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)
                """,
                (
                    "1234567890",
                    "Trabajador existente",
                    "Operario",
                    "Producción",
                    "2020-05-04",
                    "inactivo",
                    "3001112233",
                    "trabajador@example.test",
                    "EPS Ejemplo",
                    "Pensión Ejemplo",
                    "Cesantías Ejemplo",
                ),
            )
            connection.execute(
                """
                INSERT INTO workers (cedula, nombre)
                VALUES (?, ?)
                """,
                ("9999999999", "Sin cuenta portal"),
            )

        portal_db.init_db()

        with connection_scope() as connection:
            user = connection.execute(
                """
                SELECT cargo, area, fecha_ingreso, active, telefono, email,
                       correo_personal, eps, entidad_pension, entidad_cesantias
                FROM users WHERE cedula = ?
                """,
                ("1234567890",),
            ).fetchone()
            legacy_count = connection.execute(
                "SELECT COUNT(*) FROM workers_legacy"
            ).fetchone()[0]
            unmatched_legacy = connection.execute(
                """
                SELECT nombre FROM workers_legacy
                WHERE cedula = ?
                """,
                ("9999999999",),
            ).fetchone()
            remaining_workers_table = connection.execute(
                """
                SELECT 1 FROM sqlite_master
                WHERE type = 'table' AND name = 'workers'
                """
            ).fetchone()
        self.assertEqual(user["cargo"], "Operario")
        self.assertEqual(user["area"], "Producción")
        self.assertEqual(user["fecha_ingreso"], "2020-05-04")
        self.assertEqual(user["active"], 0)
        self.assertEqual(user["telefono"], "3001112233")
        self.assertIsNone(user["email"])
        self.assertEqual(
            user["correo_personal"], "trabajador@example.test"
        )
        self.assertEqual(user["eps"], "EPS Ejemplo")
        self.assertEqual(user["entidad_pension"], "Pensión Ejemplo")
        self.assertEqual(user["entidad_cesantias"], "Cesantías Ejemplo")
        self.assertEqual(legacy_count, 2)
        self.assertEqual(unmatched_legacy["nombre"], "Sin cuenta portal")
        self.assertIsNone(remaining_workers_table)

    def csrf_token(self):
        self.client.get("/login")
        with self.client.session_transaction() as state:
            return state["csrf_token"]

    def login(self, identifier, password):
        if identifier.isdigit():
            with connection_scope() as connection:
                user = connection.execute(
                    "SELECT id, email FROM users WHERE cedula = ?",
                    (identifier,),
                ).fetchone()
            if user and {"admin", "payroll", "th"}.intersection(
                get_user_modules(user["id"])
            ):
                if not user["email"]:
                    email = f"test-{identifier}@example.test"
                    with connection_scope() as connection:
                        connection.execute(
                            "UPDATE users SET email = ? WHERE id = ?",
                            (email, user["id"]),
                        )
                else:
                    email = user["email"]
                identifier = email
        return self.client.post(
            "/login",
            data={
                "csrf_token": self.csrf_token(),
                "identifier": identifier,
                "password": password,
            },
        )

    def create_admin(self):
        return create_user(
            "123456789",
            "Administradora",
            "admin",
            generate_password_hash("password-admin-segura"),
            email="admin@example.test",
        )

    def create_th(self):
        return create_user(
            "1122334455",
            "Talento Humano",
            "th",
            generate_password_hash("4455"),
            "Talento Humano",
            email="th@example.test",
        )

    def create_employee(self):
        return create_user(
            "9876543210",
            "Empleado de prueba",
            "employee",
            generate_password_hash("3210"),
            "Producción",
        )

    def create_payroll(self):
        return create_user(
            "1111222233",
            "Usuario de Nómina",
            "payroll",
            generate_password_hash("2233"),
            email="payroll@example.test",
        )

    def create_incapacity(
        self,
        employee_id,
        support_path,
        support_name="certificado-incapacidad.pdf",
    ):
        return create_incapacity_request(
            employee_id,
            "2026-11-04",
            "2026-11-06",
            3,
            "EPS de prueba",
            "Observación confidencial de prueba",
            support_name,
            str(support_path),
        )

    def test_dashboard_greeting_shows_first_name_and_first_surname(self):
        create_user(
            "9988776655",
            "PÉREZ GÓMEZ ANA MARÍA",
            "employee",
            generate_password_hash("6655"),
        )
        self.login("9988776655", "6655")

        response = self.client.get("/")

        self.assertEqual(response.status_code, 200)
        self.assertIn("Hola, Ana Pérez".encode(), response.data)
        self.assertRegex(
            response.get_data(as_text=True),
            r"Empleado\s+·\s+PORTAL DE EMPLEADOS",
        )

    def test_dashboard_greeting_reorders_two_part_surname_first_name(self):
        create_user(
            "9988776656",
            "Bohorquez Juan",
            "employee",
            generate_password_hash("6656"),
        )
        self.login("9988776656", "6656")

        response = self.client.get("/")

        self.assertEqual(response.status_code, 200)
        self.assertIn("Hola, Juan Bohorquez".encode(), response.data)

    def test_permission_signature_uses_surname_and_first_initial(self):
        self.assertEqual(
            portal_application.format_nombre_firma("Bohorquez Juan"),
            "Bohorquez J.",
        )
        self.assertEqual(
            portal_application.format_nombre_firma(
                "Bohorquez Perez Juan Manuel"
            ),
            "Bohorquez J.",
        )

    def test_dashboard_greeting_reorders_two_part_uppercase_surname_first_name(self):
        create_user(
            "9988776659",
            "BOHORQUEZ JUAN",
            "employee",
            generate_password_hash("6659"),
        )
        self.login("9988776659", "6659")

        response = self.client.get("/")

        self.assertEqual(response.status_code, 200)
        self.assertIn("Hola, Juan Bohorquez".encode(), response.data)

    def test_dashboard_greeting_shows_first_name_and_last_surname(self):
        create_user(
            "9988776657",
            "Bohorquez Perez Juan Manuel",
            "employee",
            generate_password_hash("6657"),
        )
        self.login("9988776657", "6657")

        response = self.client.get("/")

        self.assertEqual(response.status_code, 200)
        self.assertIn("Hola, Juan Bohorquez".encode(), response.data)

    def test_dashboard_greeting_handles_surnames_first_title_case(self):
        create_user(
            "9988776658",
            "Bohorquez Perez Juan Manuel",
            "employee",
            generate_password_hash("6658"),
        )
        self.login("9988776658", "6658")

        response = self.client.get("/")

        self.assertEqual(response.status_code, 200)
        self.assertIn("Hola, Juan Bohorquez".encode(), response.data)

    def test_non_employee_dashboard_keeps_hr_portal_label(self):
        self.create_admin()
        self.login("123456789", "password-admin-segura")

        response = self.client.get("/")

        self.assertEqual(response.status_code, 200)
        self.assertRegex(
            response.get_data(as_text=True),
            r"Administrador\s+·\s+PORTAL DE TALENTO HUMANO",
        )
        self.assertNotIn(b"th-erp-shell", response.data)
        self.assertIn(b'class="home-link"', response.data)

    def test_th_dashboard_shows_erp_layout_kpis_and_recent_activity(self):
        self.create_th()
        employee_id = self.create_employee()
        create_permission_request(
            employee_id,
            "2026-12-10",
            "09:00",
            "10:00",
            1,
            "Personal",
            "Cita de prueba",
            None,
            None,
        )
        completed_permission_id = create_permission_request(
            employee_id,
            "2026-12-09",
            "11:00",
            "12:00",
            1,
            "Personal",
            "Revisado",
            None,
            None,
        )
        self.create_incapacity(
            employee_id, Path(_temporary_directory.name) / "dashboard-incapacity.pdf"
        )
        create_employee_service_request(
            employee_id, "labor_certificate", "Trámite personal"
        )
        with connection_scope() as connection:
            connection.execute(
                """
                UPDATE permission_requests
                SET status = 'payroll_pending',
                    hr_reviewed_at = '2026-12-10 13:15:00'
                WHERE id = ?
                """,
                (completed_permission_id,),
            )

        self.login("1122334455", "4455")
        response = self.client.get("/")
        html = response.get_data(as_text=True)

        self.assertEqual(response.status_code, 200)
        self.assertIn("Permisos pendientes", html)
        self.assertIn("Incapacidades activas", html)
        self.assertIn("Certificaciones por emitir", html)
        self.assertIn("Trabajadores activos", html)
        self.assertIn("1 pendiente", html)
        self.assertIn("Actividad reciente", html)
        self.assertIn("Permiso aprobado", html)
        self.assertIn("Empleado de prueba", html)
        self.assertIn("th-mobile-nav", html)
        self.assertIn("Módulo TH", html)
        self.assertNotIn('class="home-link"', html)
        sidebar = html.split('<aside class="th-sidebar"', 1)[1].split(
            "</aside>", 1
        )[0]
        self.assertNotIn("Módulo TH", sidebar)
        self.assertNotIn("GOTUPLAS", sidebar)
        mobile_navigation = html.split(
            '<details class="th-mobile-nav"', 1
        )[1].split("</details>", 1)[0]
        self.assertNotIn("Cambiar módulo", sidebar)
        self.assertNotIn("Cerrar sesión", sidebar)
        self.assertNotIn("Cambiar módulo", mobile_navigation)
        self.assertNotIn("Cerrar sesión", mobile_navigation)
        self.assertIn("Cerrar sesión", html)

    def test_employee_only_mode_rejects_other_roles_and_private_routes(self):
        self.create_admin()
        self.assertEqual(
            self.login("123456789", "password-admin-segura").status_code,
            302,
        )
        portal.app.config["EMPLOYEE_ONLY_MODE"] = True

        self.assertEqual(self.client.get("/admin/usuarios").status_code, 404)
        with self.client.session_transaction() as state:
            self.assertNotIn("user_id", state)

        response = self.client.get("/")

        self.assertEqual(response.status_code, 302)
        self.assertEqual(
            self.login("123456789", "password-admin-segura").status_code,
            401,
        )
        self.assertEqual(self.client.get("/th/permisos").status_code, 404)
        self.assertEqual(self.client.get("/nomina/resumen").status_code, 404)
        self.assertEqual(
            self.client.post("/solicitudes/1/atender").status_code,
            404,
        )

    def test_employee_only_mode_allows_employee_routes(self):
        self.create_employee()
        portal.app.config["EMPLOYEE_ONLY_MODE"] = True

        self.assertEqual(self.login("9876543210", "3210").status_code, 302)
        self.assertEqual(self.client.get("/").status_code, 200)
        self.assertEqual(self.client.get("/permisos").status_code, 200)
        self.assertEqual(self.client.get("/incapacidades").status_code, 200)
        self.assertEqual(self.client.get("/solicitudes").status_code, 200)

    def test_internal_accounts_use_corporate_email_while_employees_use_cedula(self):
        create_user(
            "1122334455",
            "Talento Humano",
            "th",
            generate_password_hash("temporal-segura"),
            email="th@example.test",
            correo_personal="th.personal@example.test",
        )
        response = self.client.post(
            "/login",
            data={
                "csrf_token": self.csrf_token(),
                "identifier": "1122334455",
                "password": "temporal-segura",
            },
        )
        self.assertEqual(response.status_code, 401)

        personal_email_login = self.client.post(
            "/login",
            data={
                "csrf_token": self.csrf_token(),
                "identifier": "th.personal@example.test",
                "password": "temporal-segura",
            },
        )
        self.assertEqual(personal_email_login.status_code, 401)

        response = self.client.post(
            "/login",
            data={
                "csrf_token": self.csrf_token(),
                "identifier": "TH@EXAMPLE.TEST",
                "password": "temporal-segura",
            },
        )
        self.assertEqual(response.status_code, 302)
        with self.client.session_transaction() as state:
            self.assertIn("user_id", state)

        self.client.post("/logout", data={"csrf_token": self.csrf_token()})
        create_user(
            "9876543210",
            "Empleado de prueba",
            "employee",
            generate_password_hash("3210"),
            correo_personal="employee@example.test",
        )
        email_login = self.client.post(
            "/login",
            data={
                "csrf_token": self.csrf_token(),
                "identifier": "employee@example.test",
                "password": "3210",
            },
        )
        self.assertEqual(email_login.status_code, 401)
        self.assertEqual(self.login("9876543210", "3210").status_code, 302)

    def test_login_with_unknown_cedula_returns_unauthorized_not_server_error(self):
        response = self.client.post(
            "/login",
            data={
                "csrf_token": self.csrf_token(),
                "identifier": "1000182478",
                "password": "no-es-la-contrasena",
            },
        )
        self.assertEqual(response.status_code, 401)

    def test_admin_can_assign_corporate_email_to_existing_internal_account(self):
        self.create_admin()
        internal_user_id = create_user(
            "1122334455",
            "Talento Humano",
            "th",
            generate_password_hash("4455"),
        )
        self.login("admin@example.test", "password-admin-segura")

        response = self.client.post(
            f"/admin/usuarios/{internal_user_id}/correo",
            data={
                "csrf_token": self.csrf_token(),
                "email": "th@example.test",
                "initial_password": "temporary-internal",
            },
        )
        self.assertEqual(response.status_code, 302)

        self.client.post("/logout", data={"csrf_token": self.csrf_token()})
        cedula_login = self.client.post(
            "/login",
            data={
                "csrf_token": self.csrf_token(),
                "identifier": "1122334455",
                "password": "4455",
            },
        )
        self.assertEqual(cedula_login.status_code, 401)
        self.assertEqual(
            self.login("th@example.test", "temporary-internal").status_code, 302
        )
        self.assertEqual(self.client.get("/cuenta/contrasena").status_code, 200)

    def test_existing_employee_account_can_be_promoted_to_admin(self):
        user_id = self.create_employee()
        with patch(
            "builtins.input",
            side_effect=["9876543210", "sistemas1@abcgotuplas.com"],
        ), patch(
            "portal.cli.getpass",
            side_effect=["temporary-admin", "temporary-admin"],
        ):
            portal_application.promote_existing_admin()

        with connection_scope() as connection:
            user = connection.execute(
                """
                SELECT role, email, password_hash, must_change_password
                FROM users WHERE id = ?
                """,
                (user_id,),
            ).fetchone()
        self.assertEqual(user["role"], "admin")
        self.assertEqual(user["email"], "sistemas1@abcgotuplas.com")
        self.assertTrue(check_password_hash(user["password_hash"], "temporary-admin"))
        self.assertEqual(user["must_change_password"], 1)
        self.assertEqual(set(get_user_modules(user_id)), {"admin", "employee"})

        self.assertEqual(self.login("9876543210", "3210").status_code, 401)
        self.assertEqual(
            self.login("sistemas1@abcgotuplas.com", "temporary-admin").status_code,
            302,
        )
        self.assertEqual(self.client.get("/cuenta/contrasena").status_code, 200)

    def test_internal_module_assignment_requires_email_and_temporary_password(self):
        self.create_admin()
        employee_id = self.create_employee()
        self.login("admin@example.test", "password-admin-segura")

        response = self.client.post(
            f"/admin/usuarios/{employee_id}/modulos",
            data={
                "csrf_token": self.csrf_token(),
                "modules": ["employee", "th"],
            },
        )
        self.assertEqual(response.status_code, 302)
        with connection_scope() as connection:
            modules = {
                row["module"]
                for row in connection.execute(
                    "SELECT module FROM user_module_permissions WHERE user_id = ?",
                    (employee_id,),
                ).fetchall()
            }
        self.assertEqual(modules, {"employee"})

        self.client.post(
            f"/admin/usuarios/{employee_id}/correo",
            data={
                "csrf_token": self.csrf_token(),
                "email": "employee-internal@example.test",
            },
        )
        response = self.client.post(
            f"/admin/usuarios/{employee_id}/modulos",
            data={
                "csrf_token": self.csrf_token(),
                "modules": ["employee", "th"],
            },
        )
        self.assertEqual(response.status_code, 302)
        with connection_scope() as connection:
            modules = {
                row["module"]
                for row in connection.execute(
                    "SELECT module FROM user_module_permissions WHERE user_id = ?",
                    (employee_id,),
                ).fetchall()
            }
        self.assertEqual(modules, {"employee"})

        response = self.client.post(
            f"/admin/usuarios/{employee_id}/modulos",
            data={
                "csrf_token": self.csrf_token(),
                "modules": ["employee", "th"],
                "initial_password": "new-internal-temp",
            },
        )
        self.assertEqual(response.status_code, 302)

        self.client.post("/logout", data={"csrf_token": self.csrf_token()})
        self.assertEqual(self.login("9876543210", "3210").status_code, 401)
        self.assertEqual(
            self.login("employee-internal@example.test", "new-internal-temp").status_code,
            302,
        )
        self.assertEqual(self.client.get("/cuenta/contrasena").status_code, 200)
        self.assertEqual(self.client.get("/health").status_code, 200)

    def test_employee_request_pages_show_decisions_and_responses(self):
        employee_id = self.create_employee()
        create_permission_request(
            employee_id,
            "2026-11-04",
            "09:00",
            "10:00",
            1,
            "Personal",
            "Trámite personal",
            None,
            None,
        )
        self.create_incapacity(employee_id, Path(_temporary_directory.name) / "incapacity.pdf")
        create_employee_service_request(
            employee_id, "labor_certificate", "Trámite bancario"
        )
        with connection_scope() as connection:
            connection.execute(
                """
                UPDATE permission_requests
                SET status = 'rejected', hr_note = 'Falta información'
                WHERE employee_id = ?
                """,
                (employee_id,),
            )
            connection.execute(
                """
                UPDATE incapacity_requests
                SET status = 'payroll_pending', hr_note = 'Aprobada por Talento Humano'
                WHERE employee_id = ?
                """,
                (employee_id,),
            )
            connection.execute(
                """
                UPDATE employee_service_requests
                SET status = 'completed', processor_note = 'Documento listo',
                    processed_at = '2026-11-05T12:00:00'
                WHERE employee_id = ?
                """,
                (employee_id,),
            )

        self.login("9876543210", "3210")
        permission_page = self.client.get("/permisos")
        self.assertIn(b"No aprobado", permission_page.data)
        self.assertIn(b"Falta informaci\xc3\xb3n", permission_page.data)

        incapacity_page = self.client.get("/incapacidades")
        self.assertIn(b"Aprobada", incapacity_page.data)
        self.assertIn(b"Aprobada por Talento Humano", incapacity_page.data)

        service_page = self.client.get("/solicitudes")
        self.assertIn(b"Documento disponible", service_page.data)
        self.assertIn(b"Documento listo", service_page.data)
        self.assertIn(b"Descargar documento", service_page.data)

    def test_payroll_can_preview_permission_support_after_th_approval(self):
        employee_id = self.create_employee()
        self.create_payroll()
        support_path = portal.SUPPORT_DIRECTORY / "permission-support.jpg"
        support_path.parent.mkdir(parents=True, exist_ok=True)
        support_path.write_bytes(b"\xff\xd8\xff" + b"preview")
        request_id = create_permission_request(
            employee_id,
            "2026-11-04",
            "09:00",
            "10:00",
            1,
            "Cita médica",
            "Cita de control",
            "soporte.jpg",
            str(support_path),
        )
        self.login("1111222233", "2233")

        self.assertEqual(
            self.client.get(f"/permisos/{request_id}/soporte").status_code,
            404,
        )
        with connection_scope() as connection:
            connection.execute(
                "UPDATE permission_requests SET status = 'payroll_pending' "
                "WHERE id = ?",
                (request_id,),
            )

        preview = self.client.get(f"/permisos/{request_id}/soporte")
        self.assertEqual(preview.status_code, 200)
        preview.close()

    def test_admin_can_create_employee_with_last_four_password(self):
        self.create_admin()
        response = self.login("123456789", "password-admin-segura")
        self.assertEqual(response.status_code, 302)

        response = self.client.post(
            "/admin/usuarios",
            data={
                "csrf_token": self.csrf_token(),
                "nombre": "Empleado de prueba",
                "cedula": "9876543210",
                "area": "Producción",
            },
        )
        self.assertEqual(response.status_code, 302)
        with connection_scope() as connection:
            user = connection.execute(
                "SELECT password_hash, area, must_change_password "
                "FROM users WHERE cedula = ?",
                ("9876543210",),
            ).fetchone()
        self.assertIsNotNone(user)
        self.assertTrue(check_password_hash(user["password_hash"], "3210"))
        self.assertFalse(check_password_hash(user["password_hash"], "9876543210"))
        self.assertEqual(user["area"], "Producción")
        self.assertEqual(user["must_change_password"], 1)

    def test_admin_can_search_users_by_name_or_cedula(self):
        self.create_admin()
        self.create_employee()
        create_user(
            "1234567890",
            "Otra Persona",
            "employee",
            generate_password_hash("7890"),
        )
        self.login("123456789", "password-admin-segura")

        by_cedula = self.client.get("/admin/usuarios?buscar=9876")
        self.assertEqual(by_cedula.status_code, 200)
        self.assertIn("Empleado de prueba".encode(), by_cedula.data)
        self.assertNotIn("Otra Persona".encode(), by_cedula.data)

        by_name = self.client.get("/admin/usuarios?buscar=otra%20persona")
        self.assertEqual(by_name.status_code, 200)
        self.assertIn("Otra Persona".encode(), by_name.data)
        self.assertNotIn("Empleado de prueba".encode(), by_name.data)

    def test_admin_can_reset_user_password_and_force_password_change(self):
        self.create_admin()
        user_id = self.create_employee()
        self.login("123456789", "password-admin-segura")

        invalid_response = self.client.post(
            f"/admin/usuarios/{user_id}/contrasena",
            data={
                "csrf_token": self.csrf_token(),
                "new_password": "nueva-segura",
                "confirm_password": "otra-segura",
            },
        )
        self.assertEqual(invalid_response.status_code, 302)
        with connection_scope() as connection:
            user = connection.execute(
                "SELECT password_hash, must_change_password FROM users WHERE id = ?",
                (user_id,),
            ).fetchone()
        self.assertTrue(check_password_hash(user["password_hash"], "3210"))
        self.assertEqual(user["must_change_password"], 0)

        response = self.client.post(
            f"/admin/usuarios/{user_id}/contrasena",
            data={
                "csrf_token": self.csrf_token(),
                "new_password": "nueva-segura",
                "confirm_password": "nueva-segura",
            },
        )
        self.assertEqual(response.status_code, 302)
        with connection_scope() as connection:
            user = connection.execute(
                "SELECT password_hash, must_change_password FROM users WHERE id = ?",
                (user_id,),
            ).fetchone()
        self.assertTrue(check_password_hash(user["password_hash"], "nueva-segura"))
        self.assertEqual(user["must_change_password"], 1)

        self.client.post("/logout", data={"csrf_token": self.csrf_token()})
        response = self.login("9876543210", "nueva-segura")
        self.assertEqual(response.status_code, 302)
        self.assertEqual(response.headers["Location"], "/cuenta/contrasena")

    def test_non_admin_cannot_reset_user_password(self):
        self.create_employee()
        user_id = create_user(
            "1122334455",
            "Usuario objetivo",
            "employee",
            generate_password_hash("4433"),
        )
        self.login("9876543210", "3210")

        response = self.client.post(
            f"/admin/usuarios/{user_id}/contrasena",
            data={
                "csrf_token": self.csrf_token(),
                "new_password": "nueva-segura",
                "confirm_password": "nueva-segura",
            },
        )
        self.assertEqual(response.status_code, 403)
        with connection_scope() as connection:
            user = connection.execute(
                "SELECT password_hash, must_change_password FROM users WHERE id = ?",
                (user_id,),
            ).fetchone()
        self.assertTrue(check_password_hash(user["password_hash"], "4433"))
        self.assertEqual(user["must_change_password"], 0)

    def test_new_account_must_change_temporary_password_before_using_portal(self):
        self.create_admin()
        self.login("123456789", "password-admin-segura")
        response = self.client.post(
            "/admin/usuarios",
            data={
                "csrf_token": self.csrf_token(),
                "nombre": "Empleado de prueba",
                "cedula": "9876543210",
                "area": "Producción",
            },
        )
        self.assertEqual(response.status_code, 302)
        self.client.post("/logout", data={"csrf_token": self.csrf_token()})

        response = self.login("9876543210", "3210")
        self.assertEqual(response.status_code, 302)
        self.assertEqual(response.headers["Location"], "/cuenta/contrasena")
        response = self.client.get("/admin/usuarios")
        self.assertEqual(response.status_code, 302)
        self.assertEqual(response.headers["Location"], "/cuenta/contrasena")

        response = self.client.post(
            "/cuenta/contrasena",
            data={
                "csrf_token": self.csrf_token(),
                "current_password": "3210",
                "new_password": "12345",
                "confirm_password": "12345",
            },
        )
        self.assertEqual(response.status_code, 400)

        response = self.client.post(
            "/cuenta/contrasena",
            data={
                "csrf_token": self.csrf_token(),
                "current_password": "3210",
                "new_password": "abc123",
                "confirm_password": "abc123",
            },
        )
        self.assertEqual(response.status_code, 302)
        self.assertEqual(response.headers["Location"], "/")
        response = self.client.get("/")
        self.assertEqual(response.status_code, 200)

        with connection_scope() as connection:
            user = connection.execute(
                "SELECT password_hash, must_change_password FROM users "
                "WHERE cedula = ?",
                ("9876543210",),
            ).fetchone()
        self.assertEqual(user["must_change_password"], 0)
        self.assertTrue(
            check_password_hash(user["password_hash"], "abc123")
        )

    def test_account_creation_requires_area(self):
        self.create_admin()
        self.login("123456789", "password-admin-segura")
        response = self.client.post(
            "/admin/usuarios",
            data={
                "csrf_token": self.csrf_token(),
                "nombre": "Empleado sin área",
                "cedula": "9876543210",
            },
        )
        self.assertEqual(response.status_code, 302)
        with connection_scope() as connection:
            user = connection.execute(
                "SELECT id FROM users WHERE cedula = ?", ("9876543210",)
            ).fetchone()
        self.assertIsNone(user)

    def test_admin_can_create_payroll_user(self):
        self.create_admin()
        self.login("123456789", "password-admin-segura")
        response = self.client.post(
            "/admin/usuarios",
            data={
                "csrf_token": self.csrf_token(),
                "nombre": "Usuario de Nómina",
                "cedula": "1111222233",
                "role": "payroll",
                "area": "Nómina",
                "email": "nomina@example.test",
                "initial_password": "nomina-temporal",
            },
        )
        self.assertEqual(response.status_code, 302)
        with connection_scope() as connection:
            user = connection.execute(
                "SELECT role, area FROM users WHERE cedula = ?", ("1111222233",)
            ).fetchone()
        self.assertEqual(user["role"], "payroll")
        self.assertEqual(user["area"], "Nómina")
        with connection_scope() as connection:
            user = connection.execute(
                "SELECT email, password_hash, must_change_password "
                "FROM users WHERE cedula = ?",
                ("1111222233",),
            ).fetchone()
        self.assertEqual(user["email"], "nomina@example.test")
        self.assertTrue(check_password_hash(user["password_hash"], "nomina-temporal"))
        self.assertEqual(user["must_change_password"], 1)
        response = self.client.get("/admin/usuarios")
        self.assertEqual(response.status_code, 200)
        self.assertIn("Nómina".encode(), response.data)

    def test_admin_and_th_manage_workers_as_portal_users(self):
        self.create_admin()
        self.login("123456789", "password-admin-segura")

        form = self.client.get("/trabajadores/nuevo")
        self.assertEqual(form.status_code, 200)
        self.assertIn("Término fijo".encode(), form.data)
        self.assertIn("Obra o labor".encode(), form.data)

        invalid_contract_response = self.client.post(
            "/trabajadores/nuevo",
            data={
                "csrf_token": self.csrf_token(),
                "cedula": "1000098765",
                "nombre": "Contrato inválido",
                "tipo_contrato": "Contrato desconocido",
                "estado": "activo",
            },
        )
        self.assertEqual(invalid_contract_response.status_code, 400)

        invalid_expiration_response = self.client.post(
            "/trabajadores/nuevo",
            data={
                "csrf_token": self.csrf_token(),
                "cedula": "1000098765",
                "nombre": "Vencimiento inválido",
                "fecha_ingreso": "2024-01-01",
                "tipo_contrato": "Término fijo",
                "fecha_vencimiento_contrato": "2023-12-31",
                "estado": "activo",
            },
        )
        self.assertEqual(invalid_expiration_response.status_code, 400)

        invalid_salary_response = self.client.post(
            "/trabajadores/nuevo",
            data={
                "csrf_token": self.csrf_token(),
                "cedula": "1000098765",
                "nombre": "Salario inválido",
                "tipo_contrato": "Término fijo",
                "salario": "-1",
                "estado": "activo",
            },
        )
        self.assertEqual(invalid_salary_response.status_code, 400)

        response = self.client.post(
            "/trabajadores/nuevo",
            data={
                "csrf_token": self.csrf_token(),
                "cedula": "1000012345",
                "nombre": "María Trabajadora",
                "cargo": "Operaria",
                "area": "Producción",
                "fecha_ingreso": "2022-01-03",
                "tipo_contrato": "Término fijo",
                "fecha_vencimiento_contrato": "2026-12-31",
                "salario": "2500000",
                "estado": "activo",
                "telefono": "3001234567",
                "correo": "maria@example.test",
                "eps": "EPS Ejemplo",
                "entidad_pension": "Pensión Ejemplo",
                "entidad_cesantias": "Cesantías Ejemplo",
            },
        )
        self.assertEqual(response.status_code, 302)
        with connection_scope() as connection:
            worker = connection.execute(
                """
                SELECT id, nombre, role, area, cargo, fecha_ingreso,
                       tipo_contrato, fecha_vencimiento_contrato, active,
                       salario, telefono, email, correo_personal, eps,
                       entidad_pension, entidad_cesantias,
                       password_hash, must_change_password
                FROM users WHERE cedula = ?
                """,
                ("1000012345",),
            ).fetchone()
        self.assertEqual(worker["nombre"], "María Trabajadora")
        self.assertEqual(worker["role"], "employee")
        self.assertEqual(worker["area"], "Producción")
        self.assertEqual(worker["cargo"], "Operaria")
        self.assertEqual(worker["tipo_contrato"], "Término fijo")
        self.assertEqual(
            worker["fecha_vencimiento_contrato"], "2026-12-31"
        )
        self.assertEqual(worker["salario"], 2500000)
        self.assertIsNone(worker["email"])
        self.assertEqual(worker["correo_personal"], "maria@example.test")
        self.assertEqual(worker["eps"], "EPS Ejemplo")
        self.assertEqual(worker["entidad_pension"], "Pensión Ejemplo")
        self.assertEqual(worker["entidad_cesantias"], "Cesantías Ejemplo")
        self.assertTrue(check_password_hash(worker["password_hash"], "2345"))
        self.assertEqual(worker["must_change_password"], 1)
        self.assertEqual(get_user_modules(worker["id"]), ["employee"])

        profile = self.client.get(f"/trabajadores/{worker['id']}")
        self.assertEqual(profile.status_code, 200)
        for profile_text in (
            "Perfil del trabajador",
            "María Trabajadora",
            "Información laboral",
            "Datos de contacto",
            "Afiliaciones",
            "Término fijo",
            "31 dic. 2026",
            "Salario mensual",
            "$ 2.500.000",
            "Correo personal",
            "maria@example.test",
        ):
            self.assertIn(profile_text.encode(), profile.data)
        self.assertIn(
            f'href="/trabajadores/{worker["id"]}/editar"'.encode(),
            profile.data,
        )
        self.assertEqual(self.client.get("/trabajadores/999999").status_code, 404)

        upload_response = self.client.post(
            f"/trabajadores/{worker['id']}/documentos",
            data={
                "csrf_token": self.csrf_token(),
                "folder_key": "vinculacion",
                "document": (BytesIO(b"%PDF-1.4\ncontrato de prueba"), "../contrato.pdf"),
            },
            content_type="multipart/form-data",
        )
        self.assertEqual(upload_response.status_code, 302)
        with connection_scope() as connection:
            document = connection.execute(
                """
                SELECT id, folder_key, original_name, storage_key, file_size
                FROM worker_documents
                WHERE worker_id = ?
                """,
                (worker["id"],),
            ).fetchone()
        self.assertEqual(document["folder_key"], "vinculacion")
        self.assertEqual(document["original_name"], "contrato.pdf")
        stored_document = (
            portal_application.WORKER_DOCUMENTS_DIRECTORY
            / document["storage_key"]
        )
        self.assertTrue(stored_document.is_file())
        download_response = self.client.get(
            f"/trabajadores/{worker['id']}/documentos/{document['id']}"
        )
        self.assertEqual(download_response.status_code, 200)
        self.assertTrue(download_response.data.startswith(b"%PDF-1.4"))
        self.assertEqual(
            download_response.headers["Cache-Control"], "private, no-store"
        )
        download_response.close()

        medical_upload_response = self.client.post(
            f"/trabajadores/{worker['id']}/documentos",
            data={
                "csrf_token": self.csrf_token(),
                "folder_key": "otros_examenes_medicos",
                "document": (BytesIO(b"%PDF-1.4\nexamen de prueba"), "examen.pdf"),
            },
            content_type="multipart/form-data",
        )
        self.assertEqual(medical_upload_response.status_code, 302)
        with connection_scope() as connection:
            medical_document = connection.execute(
                """
                SELECT id FROM worker_documents
                WHERE worker_id = ? AND folder_key = ?
                """,
                (worker["id"], "otros_examenes_medicos"),
            ).fetchone()
        self.assertIsNotNone(medical_document)
        document_profile = self.client.get(
            f"/trabajadores/{worker['id']}"
        )
        self.assertIn("contrato.pdf".encode(), document_profile.data)
        self.assertIn("1. PRE-INGRESO".encode(), document_profile.data)
        self.assertIn(
            "11. OTROS EXÁMENES MÉDICOS".encode(),
            document_profile.data,
        )

        duplicate_response = self.client.post(
            "/trabajadores/nuevo",
            data={
                "csrf_token": self.csrf_token(),
                "cedula": "1000012345",
                "nombre": "Registro duplicado",
                "tipo_contrato": "Término fijo",
                "estado": "activo",
            },
        )
        self.assertEqual(duplicate_response.status_code, 409)

        self.client.post("/logout", data={"csrf_token": self.csrf_token()})
        self.assertEqual(self.login("1000012345", "2345").status_code, 302)
        self.assertEqual(self.client.get("/cuenta/contrasena").status_code, 200)
        self.client.post("/logout", data={"csrf_token": self.csrf_token()})
        self.create_th()
        self.login("1122334455", "4455")
        medical_download = self.client.get(
            f"/trabajadores/{worker['id']}/documentos/{medical_document['id']}"
        )
        self.assertEqual(medical_download.status_code, 200)
        self.assertTrue(medical_download.data.startswith(b"%PDF-1.4"))
        medical_download.close()
        listing = self.client.get("/trabajadores?buscar=María")
        self.assertEqual(listing.status_code, 200)
        self.assertIn("María Trabajadora".encode(), listing.data)
        self.assertIn("Término fijo".encode(), listing.data)
        self.assertIn(
            f'href="/trabajadores/{worker["id"]}"'.encode(),
            listing.data,
        )
        self.assertIn("31 dic. 2026".encode(), listing.data)
        self.assertIn("$ 2.500.000".encode(), listing.data)
        self.assertIn("maria@example.test".encode(), listing.data)
        self.assertEqual(
            self.client.get(f"/trabajadores/{worker['id']}/editar").status_code,
            200,
        )
        response = self.client.post(
            f"/trabajadores/{worker['id']}/editar",
            data={
                "csrf_token": self.csrf_token(),
                "cedula": "1000012345",
                "nombre": "María Trabajadora",
                "cargo": "Operaria",
                "area": "Producción",
                "fecha_ingreso": "2022-01-03",
                "tipo_contrato": "Término indefinido",
                "fecha_vencimiento_contrato": "2027-01-10",
                "salario": "3000000",
                "estado": "inactivo",
                "telefono": "3001234567",
                "correo": "maria@example.test",
                "eps": "EPS Ejemplo",
                "entidad_pension": "Pensión Ejemplo",
                "entidad_cesantias": "Cesantías Ejemplo",
            },
        )
        self.assertEqual(response.status_code, 302)
        with connection_scope() as connection:
            updated_worker = connection.execute(
                "SELECT active, tipo_contrato, fecha_vencimiento_contrato, "
                "salario, email, correo_personal "
                "FROM users WHERE id = ?",
                (worker["id"],),
            ).fetchone()
        self.assertEqual(updated_worker["active"], 0)
        self.assertEqual(updated_worker["tipo_contrato"], "Término indefinido")
        self.assertEqual(
            updated_worker["fecha_vencimiento_contrato"], "2027-01-10"
        )
        self.assertEqual(updated_worker["salario"], 3000000)
        self.assertIsNone(updated_worker["email"])
        self.assertEqual(
            updated_worker["correo_personal"], "maria@example.test"
        )
        self.client.post("/logout", data={"csrf_token": self.csrf_token()})
        self.assertEqual(self.login("1000012345", "2345").status_code, 401)

    def test_workers_warn_for_active_contracts_expiring_within_15_days(self):
        self.create_admin()
        self.login("123456789", "password-admin-segura")

        expiration_cases = (
            ("1000015000", "Vence hoy", 0, True),
            ("1000015001", "Vence pronto", 15, True),
            ("1000015002", "Vence después", 16, False),
        )
        worker_ids = {}
        for cedula, nombre, days_until_expiration, should_warn in expiration_cases:
            response = self.client.post(
                "/trabajadores/nuevo",
                data={
                    "csrf_token": self.csrf_token(),
                    "cedula": cedula,
                    "nombre": nombre,
                    "fecha_ingreso": (date.today() - timedelta(days=30)).isoformat(),
                    "tipo_contrato": "Término fijo",
                    "fecha_vencimiento_contrato": (
                        date.today() + timedelta(days=days_until_expiration)
                    ).isoformat(),
                    "estado": "activo",
                },
            )
            self.assertEqual(response.status_code, 302)
            with connection_scope() as connection:
                worker = connection.execute(
                    "SELECT id FROM users WHERE cedula = ?", (cedula,)
                ).fetchone()
            worker_ids[nombre] = worker["id"]

        listing = self.client.get("/trabajadores")
        self.assertEqual(listing.status_code, 200)
        self.assertIn("Alerta: 2".encode(), listing.data)
        self.assertIn("contratos vencen".encode(), listing.data)
        self.assertEqual(
            listing.data.count(b'class="worker-contract-warning"'), 2
        )
        warning_rows = [
            row.split(b"</tr>", 1)[0]
            for row in listing.data.split(
                b'<tr class="worker-contract-warning">'
            )[1:]
        ]
        self.assertTrue(any(b"Vence hoy" in row for row in warning_rows))
        self.assertTrue(any(b"Vence pronto" in row for row in warning_rows))
        self.assertFalse(
            any("Vence después".encode() in row for row in warning_rows)
        )
        for _, nombre, _, _ in expiration_cases:
            self.assertIn(nombre.encode(), listing.data)

        profile = self.client.get(
            f"/trabajadores/{worker_ids['Vence pronto']}"
        )
        self.assertEqual(profile.status_code, 200)
        self.assertIn(b"worker-contract-warning-hero", profile.data)
        self.assertIn(b"vence en 15 d\xc3\xadas", profile.data)

    def test_payroll_and_employee_cannot_access_workers(self):
        self.create_payroll()
        self.login("1111222233", "2233")
        self.assertEqual(self.client.get("/trabajadores").status_code, 403)
        self.assertEqual(self.client.get("/trabajadores/1").status_code, 403)
        self.assertEqual(
            self.client.get("/trabajadores/1/documentos/1").status_code,
            403,
        )

        self.client.post("/logout", data={"csrf_token": self.csrf_token()})
        self.create_employee()
        self.login("9876543210", "3210")
        self.assertEqual(self.client.get("/trabajadores").status_code, 403)
        self.assertEqual(self.client.get("/trabajadores/1").status_code, 403)
        self.assertEqual(
            self.client.get("/trabajadores/1/documentos/1").status_code,
            403,
        )

    def test_workers_cannot_deactivate_the_last_admin_account(self):
        admin_id = self.create_admin()
        self.create_th()
        self.login("1122334455", "4455")

        response = self.client.post(
            f"/trabajadores/{admin_id}/editar",
            data={
                "csrf_token": self.csrf_token(),
                "cedula": "123456789",
                "nombre": "Administradora",
                "cargo": "",
                "area": "",
                "fecha_ingreso": "",
                "tipo_contrato": "Término indefinido",
                "estado": "inactivo",
                "telefono": "",
                "correo": "admin@example.test",
                "eps": "",
                "entidad_pension": "",
                "entidad_cesantias": "",
            },
        )
        self.assertEqual(response.status_code, 400)
        with connection_scope() as connection:
            admin = connection.execute(
                "SELECT active FROM users WHERE id = ?", (admin_id,)
            ).fetchone()
        self.assertEqual(admin["active"], 1)

    def test_worker_edit_changes_personal_email_without_changing_corporate_login(self):
        th_id = self.create_th()
        self.login("1122334455", "4455")

        payload = {
            "csrf_token": self.csrf_token(),
            "cedula": "1122334455",
            "nombre": "Talento Humano",
            "cargo": "",
            "area": "Talento Humano",
            "fecha_ingreso": "",
            "tipo_contrato": "Término indefinido",
            "estado": "activo",
            "telefono": "",
            "correo": "otro@example.test",
            "eps": "",
            "entidad_pension": "",
            "entidad_cesantias": "",
        }
        response = self.client.post(
            f"/trabajadores/{th_id}/editar",
            data=payload,
        )
        self.assertEqual(response.status_code, 302)
        with connection_scope() as connection:
            user = connection.execute(
                "SELECT email, correo_personal, active FROM users WHERE id = ?",
                (th_id,),
            ).fetchone()
        self.assertEqual(user["email"], "th@example.test")
        self.assertEqual(user["correo_personal"], "otro@example.test")
        self.assertEqual(user["active"], 1)

        payload["estado"] = "inactivo"
        response = self.client.post(
            f"/trabajadores/{th_id}/editar",
            data=payload,
        )
        self.assertEqual(response.status_code, 400)
        with connection_scope() as connection:
            user = connection.execute(
                "SELECT active FROM users WHERE id = ?", (th_id,)
            ).fetchone()
        self.assertEqual(user["active"], 1)

    def test_admin_can_assign_area_manager_responsibilities(self):
        self.create_admin()
        self.create_employee()
        manager_id = create_user(
            "2222333344",
            "Jefe de Producción",
            "employee",
            generate_password_hash("3344"),
            "Jefatura",
        )
        self.login("123456789", "password-admin-segura")

        page = self.client.get("/admin/usuarios")
        self.assertEqual(page.status_code, 200)
        self.assertIn("Asignar como jefe".encode(), page.data)
        response = self.client.post(
            f"/admin/usuarios/{manager_id}/jefatura",
            data={
                "csrf_token": self.csrf_token(),
                "areas": ["Producción"],
            },
        )
        self.assertEqual(response.status_code, 302)
        with connection_scope() as connection:
            areas = connection.execute(
                "SELECT area FROM area_manager_areas WHERE user_id = ?",
                (manager_id,),
            ).fetchall()
        self.assertEqual([row["area"] for row in areas], ["Producción"])

    def test_admin_can_create_admin_and_th_accounts(self):
        self.create_admin()
        self.login("123456789", "password-admin-segura")
        for cedula, role, area in (
            ("1111111111", "admin", "Administración"),
            ("2222222222", "th", "Talento Humano"),
        ):
            response = self.client.post(
                "/admin/usuarios",
                data={
                    "csrf_token": self.csrf_token(),
                    "nombre": f"Cuenta {role}",
                    "cedula": cedula,
                    "area": area,
                    "role": role,
                    "email": f"{cedula}@example.test",
                    "initial_password": "temporal-segura",
                },
            )
            self.assertEqual(response.status_code, 302)
        with connection_scope() as connection:
            roles = connection.execute(
                "SELECT role FROM users WHERE cedula IN (?, ?) ORDER BY cedula",
                ("1111111111", "2222222222"),
            ).fetchall()
        self.assertEqual([row["role"] for row in roles], ["admin", "th"])

    def test_admin_can_reactivate_a_deactivated_user(self):
        self.create_admin()
        employee_id = self.create_employee()
        with connection_scope() as connection:
            connection.execute(
                "UPDATE users SET active = 0 WHERE id = ?", (employee_id,)
            )
        self.login("123456789", "password-admin-segura")
        response = self.client.post(
            f"/admin/usuarios/{employee_id}/activar",
            data={"csrf_token": self.csrf_token()},
        )
        self.assertEqual(response.status_code, 302)
        with connection_scope() as connection:
            active = connection.execute(
                "SELECT active FROM users WHERE id = ?", (employee_id,)
            ).fetchone()["active"]
        self.assertEqual(active, 1)
        self.client.post("/logout", data={"csrf_token": self.csrf_token()})
        response = self.login("9876543210", "3210")
        self.assertEqual(response.status_code, 302)

    def test_existing_database_migrates_to_th_role_without_losing_requests(self):
        legacy_path = Path(_temporary_directory.name) / "legacy-portal.db"
        legacy_connection = sqlite3.connect(legacy_path)
        try:
            with legacy_connection:
                legacy_connection.execute(
                    """
                    CREATE TABLE users (
                        id INTEGER PRIMARY KEY AUTOINCREMENT,
                        cedula TEXT NOT NULL UNIQUE,
                        nombre TEXT NOT NULL,
                        role TEXT NOT NULL CHECK (role IN ('admin', 'employee')),
                        password_hash TEXT NOT NULL,
                        active INTEGER NOT NULL DEFAULT 1 CHECK (active IN (0, 1)),
                        created_at TEXT NOT NULL DEFAULT CURRENT_TIMESTAMP,
                        salario INTEGER
                    )
                    """
                )
                legacy_connection.execute(
                    """
                    CREATE TABLE permission_requests (
                        id INTEGER PRIMARY KEY,
                        employee_id INTEGER NOT NULL REFERENCES users(id),
                        created_at TEXT NOT NULL DEFAULT CURRENT_TIMESTAMP,
                        status TEXT NOT NULL
                    )
                    """
                )
                legacy_connection.execute(
                    """
                    INSERT INTO users (cedula, nombre, role, password_hash, salario)
                    VALUES ('123456789', 'Admin legado', 'admin', 'hash-existente', 2500000)
                    """
                )
                legacy_connection.execute(
                    "INSERT INTO permission_requests (id, employee_id, status) "
                    "VALUES (7, 1, 'pending')"
                )
        finally:
            legacy_connection.close()

        original_path = portal_db.DB_PATH
        portal_db.DB_PATH = legacy_path
        try:
            portal_db.init_db()
            with connection_scope() as connection:
                admin = connection.execute(
                    "SELECT cedula, role, salario FROM users"
                ).fetchone()
                admin_password_state = connection.execute(
                    "SELECT must_change_password FROM users WHERE id = 1"
                ).fetchone()
                area_column = connection.execute(
                    "PRAGMA table_info(users)"
                ).fetchall()
                connection.execute(
                    """
                    INSERT INTO users (cedula, nombre, role, password_hash)
                    VALUES ('1111222233', 'Nómina', 'payroll', 'hash')
                    """
                )
                connection.execute(
                    """
                    INSERT INTO users (cedula, nombre, role, password_hash)
                    VALUES ('2222333344', 'TH', 'th', 'hash')
                    """
                )
                permission = connection.execute(
                    "SELECT employee_id, status FROM permission_requests WHERE id = 7"
                ).fetchone()
                foreign_key_errors = connection.execute(
                    "PRAGMA foreign_key_check"
                ).fetchall()
            self.assertEqual(admin["cedula"], "123456789")
            self.assertEqual(admin["role"], "admin")
            self.assertEqual(admin["salario"], 2500000)
            self.assertIn("area", {row["name"] for row in area_column})
            self.assertEqual(admin_password_state["must_change_password"], 0)
            self.assertEqual(permission["employee_id"], 1)
            self.assertEqual(permission["status"], "pending")
            self.assertEqual(foreign_key_errors, [])
        finally:
            portal_db.DB_PATH = original_path

    def test_existing_database_adds_password_change_flag_without_rebuilding_users(self):
        existing_path = Path(_temporary_directory.name) / "existing-portal.db"
        existing_connection = sqlite3.connect(existing_path)
        try:
            existing_connection.execute(
                """
                CREATE TABLE users (
                    id INTEGER PRIMARY KEY AUTOINCREMENT,
                    cedula TEXT NOT NULL UNIQUE,
                    nombre TEXT NOT NULL,
                    role TEXT NOT NULL
                        CHECK (role IN ('admin', 'th', 'employee', 'payroll')),
                    password_hash TEXT NOT NULL,
                    active INTEGER NOT NULL DEFAULT 1,
                    created_at TEXT NOT NULL DEFAULT CURRENT_TIMESTAMP,
                    area TEXT NOT NULL DEFAULT '',
                    email TEXT
                )
                """
            )
            existing_connection.execute(
                """
                INSERT INTO users (cedula, nombre, role, password_hash, area, email)
                VALUES ('123456789', 'Admin existente', 'admin', 'hash', 'TH',
                        'admin@example.test')
                """
            )
            existing_connection.execute(
                """
                INSERT INTO users (cedula, nombre, role, password_hash, area, email)
                VALUES ('9876543210', 'Empleado existente', 'employee',
                        'hash-empleado', 'Producción', 'personal@example.test')
                """
            )
            existing_connection.commit()
        finally:
            existing_connection.close()

        original_path = portal_db.DB_PATH
        portal_db.DB_PATH = existing_path
        try:
            portal_db.init_db()
            with connection_scope() as connection:
                user = connection.execute(
                    """
                    SELECT cedula, nombre, area, must_change_password,
                           fecha_vencimiento_contrato, salario, email,
                           correo_personal
                    FROM users WHERE id = 1
                    """
                ).fetchone()
                employee = connection.execute(
                    "SELECT email, correo_personal FROM users WHERE cedula = ?",
                    ("9876543210",),
                ).fetchone()
            self.assertEqual(
                tuple(user),
                (
                    "123456789",
                    "Admin existente",
                    "TH",
                    0,
                    "",
                    None,
                    "admin@example.test",
                    None,
                ),
            )
            self.assertIsNone(employee["email"])
            self.assertEqual(
                employee["correo_personal"], "personal@example.test"
            )
            with connection_scope() as connection:
                connection.execute(
                    "UPDATE users SET email = ? WHERE cedula = ?",
                    ("corporate@example.test", "9876543210"),
                )
            portal_db.init_db()
            with connection_scope() as connection:
                employee = connection.execute(
                    "SELECT email, correo_personal FROM users WHERE cedula = ?",
                    ("9876543210",),
                ).fetchone()
            self.assertEqual(employee["email"], "corporate@example.test")
            self.assertEqual(
                employee["correo_personal"], "personal@example.test"
            )
        finally:
            portal_db.DB_PATH = original_path

    def test_employee_sees_hr_services_without_other_portals(self):
        self.create_employee()
        response = self.login("9876543210", "3210")
        self.assertEqual(response.status_code, 302)

        response = self.client.get("/")
        self.assertEqual(response.status_code, 200)
        self.assertIn(b"Solicitar un permiso", response.data)
        self.assertIn(b"Reportar una incapacidad", response.data)
        self.assertIn(b"/incapacidades", response.data)
        self.assertIn(b"Pedir documentos laborales", response.data)
        self.assertIn(b"/solicitudes", response.data)
        self.assertNotIn(b"Otros tr\xc3\xa1mites de Talento Humano", response.data)
        self.assertNotIn(b"https://salidas.example.test/salidas", response.data)
        self.assertNotIn(b"Control de salidas", response.data)
        self.assertNotIn(b"Capacitaci\xc3\xb3n", response.data)
        self.assertNotIn(b"javascript:alert", response.data)
        self.assertNotIn(b"Administrar usuarios", response.data)

    def test_admin_still_sees_existing_modules(self):
        self.create_admin()
        self.login("123456789", "password-admin-segura")
        response = self.client.get("/")
        self.assertEqual(response.status_code, 200)
        self.assertIn(b"https://salidas.example.test/salidas", response.data)
        self.assertIn(b"Control de salidas", response.data)
        self.assertIn(b"Capacitaci\xc3\xb3n", response.data)
        self.assertNotIn(b"Gestion de permisos", response.data)
        self.assertNotIn("Gestión de permisos".encode(), response.data)
        self.assertIn("Reportes de Talento Humano".encode(), response.data)
        self.assertIn(b"Administrar usuarios", response.data)

    def test_wellbeing_is_inside_th_and_available_to_admin_and_th(self):
        self.create_admin()
        self.create_th()
        for email, password in (
            ("admin@example.test", "password-admin-segura"),
            ("th@example.test", "4455"),
        ):
            client = portal.app.test_client()
            client.get("/login")
            with client.session_transaction() as state:
                csrf_token = state["csrf_token"]
            login_response = client.post(
                "/login",
                data={
                    "csrf_token": csrf_token,
                    "identifier": email,
                    "password": password,
                },
            )
            self.assertEqual(login_response.status_code, 302)

            home = client.get("/")
            self.assertEqual(home.status_code, 200)
            self.assertIn(b'href="/th/bienestar"', home.data)
            if email == "admin@example.test":
                self.assertIn(b"Administrar usuarios", home.data)
            else:
                self.assertIn("Operación".encode(), home.data)
                self.assertIn("Trabajadores".encode(), home.data)

            wellbeing = client.get("/th/bienestar")
            self.assertEqual(wellbeing.status_code, 200)
            self.assertIn("Bienestar organizacional".encode(), wellbeing.data)
            self.assertIn("Programas y actividades".encode(), wellbeing.data)

    def test_employee_cannot_open_wellbeing(self):
        self.create_employee()
        self.login("9876543210", "3210")

        wellbeing = self.client.get("/th/bienestar")
        self.assertEqual(wellbeing.status_code, 403)

    def test_th_sidebar_is_shared_across_th_pages(self):
        self.create_th()
        self.login("1122334455", "4455")

        for path in (
            "/",
            "/th/permisos",
            "/th/incapacidades",
            "/th/solicitudes",
            "/th/bienestar",
            "/trabajadores",
            "/trabajadores/nuevo",
            "/th/reportes",
        ):
            with self.subTest(path=path):
                response = self.client.get(path)
                self.assertEqual(response.status_code, 200)
                self.assertIn(b'class="th-sidebar"', response.data)
                self.assertIn(b'href="/th/bienestar"', response.data)

    def test_th_user_can_switch_to_employee_module(self):
        create_user(
            "5566778899",
            "Bohorquez Juan",
            "th",
            generate_password_hash("8899"),
            "Talento Humano",
            modules={"th", "employee"},
        )
        self.login("5566778899", "8899")

        home_response = self.client.get("/")
        self.assertEqual(home_response.status_code, 302)
        picker = self.client.get("/modulos")
        self.assertEqual(picker.status_code, 200)
        self.assertIn(b"Empleado", picker.data)
        self.assertIn("Talento Humano".encode(), picker.data)
        self.assertIn("Solicita permisos".encode(), picker.data)
        self.assertIn("Revisa permisos".encode(), picker.data)
        self.assertNotIn(b'value="bienestar"', picker.data)
        self.assertIn(b'<div class="row g-4 module-picker-options">', picker.data)
        self.assertIn(b"col-12 col-md-6", picker.data)
        self.assertIn(b"card h-100 bg-white shadow-sm rounded-3", picker.data)

        selected = self.client.post(
            "/modulos",
            data={"csrf_token": self.csrf_token(), "module": "employee"},
        )
        self.assertEqual(selected.status_code, 302)
        self.assertEqual(self.client.get("/permisos").status_code, 200)

        self.client.post(
            "/modulos",
            data={"csrf_token": self.csrf_token(), "module": "th"},
        )
        self.assertEqual(self.client.get("/th/permisos").status_code, 200)

    def test_th_has_permission_access_but_not_admin_user_management(self):
        self.create_th()
        self.login("1122334455", "4455")
        dashboard = self.client.get("/")
        self.assertEqual(dashboard.status_code, 200)
        self.assertIn("Revisar permisos".encode(), dashboard.data)
        self.assertIn("Entregar certificaciones laborales".encode(), dashboard.data)
        self.assertNotIn(b"Administrar usuarios", dashboard.data)
        self.assertEqual(self.client.get("/th/permisos").status_code, 200)
        self.assertEqual(self.client.get("/admin/usuarios").status_code, 403)
        self.assertEqual(self.client.get("/th/incapacidades").status_code, 200)
        self.assertEqual(self.client.get("/th/solicitudes").status_code, 200)
        self.assertEqual(self.client.get("/nomina/desprendibles").status_code, 403)
        self.assertEqual(self.client.get("/th/reportes").status_code, 200)

    def test_hr_queues_filter_by_employee_date_and_status(self):
        self.create_th()
        employee_id = self.create_employee()
        other_employee_id = create_user(
            "1212121212",
            "Otro empleado",
            "employee",
            generate_password_hash("1212"),
            "Administración",
        )
        matching_permission_id = create_permission_request(
            employee_id,
            "2026-11-04",
            "09:00",
            "10:00",
            1.0,
            "Personal",
            "Asunto personal",
            None,
            None,
        )
        other_permission_id = create_permission_request(
            other_employee_id,
            "2026-10-04",
            "09:00",
            "10:00",
            1.0,
            "Personal",
            "Otro asunto",
            None,
            None,
        )
        support_path = Path(_temporary_directory.name) / "filter-support.pdf"
        support_path.write_bytes(b"%PDF-1.4\ncertificado")
        matching_incapacity_id = self.create_incapacity(
            employee_id, support_path
        )
        other_incapacity_id = create_incapacity_request(
            other_employee_id,
            "2026-10-04",
            "2026-10-06",
            3,
            "",
            "",
            "otro-certificado.pdf",
            str(support_path),
        )
        matching_service_id = create_employee_service_request(
            employee_id, "labor_certificate", "Trámite bancario"
        )
        other_service_id = create_employee_service_request(
            other_employee_id, "labor_certificate", "Otro trámite"
        )
        with connection_scope() as connection:
            connection.execute(
                "UPDATE permission_requests SET status = 'rejected' WHERE id = ?",
                (other_permission_id,),
            )
            connection.execute(
                "UPDATE incapacity_requests SET status = 'rejected' WHERE id = ?",
                (other_incapacity_id,),
            )
            connection.execute(
                "UPDATE employee_service_requests "
                "SET status = 'completed', created_at = '2026-10-04 10:00:00' "
                "WHERE id = ?",
                (other_service_id,),
            )
            connection.execute(
                "UPDATE employee_service_requests "
                "SET created_at = '2026-11-04 10:00:00' WHERE id = ?",
                (matching_service_id,),
            )

        self.login("1122334455", "4455")
        filters = (
            "?empleado=9876543210&desde=2026-11-04&"
            "hasta=2026-11-05&estado=pending"
        )
        for endpoint, matching_id, other_id in (
            ("/th/permisos", matching_permission_id, other_permission_id),
            ("/th/incapacidades", matching_incapacity_id, other_incapacity_id),
            ("/th/solicitudes", matching_service_id, other_service_id),
        ):
            with self.subTest(endpoint=endpoint):
                response = self.client.get(endpoint + filters)
                self.assertEqual(response.status_code, 200)
                self.assertIn(b"Empleado de prueba", response.data)
                self.assertNotIn(b"Otro empleado", response.data)
                self.assertIn(b"1 resultado", response.data)
                self.assertNotEqual(matching_id, other_id)

        self.assertEqual(
            self.client.get("/th/permisos?desde=no-es-fecha").status_code,
            400,
        )
        self.assertEqual(
            self.client.get(
                "/th/incapacidades?desde=2026-11-06&hasta=2026-11-04"
            ).status_code,
            400,
        )
        self.assertEqual(
            self.client.get("/th/solicitudes?estado=otro").status_code,
            400,
        )

    def test_payroll_queues_filter_by_employee_date_and_status(self):
        self.create_payroll()
        employee_id = self.create_employee()
        other_employee_id = create_user(
            "1212121212",
            "Otro empleado",
            "employee",
            generate_password_hash("1212"),
            "Administración",
        )
        matching_permission_id = create_permission_request(
            employee_id,
            "2026-11-04",
            "09:00",
            "10:00",
            1.0,
            "Personal",
            "Asunto personal",
            None,
            None,
        )
        completed_permission_id = create_permission_request(
            other_employee_id,
            "2026-11-04",
            "09:00",
            "10:00",
            1.0,
            "Personal",
            "Otro asunto",
            None,
            None,
        )
        support_path = Path(_temporary_directory.name) / "payroll-filter.pdf"
        support_path.write_bytes(b"%PDF-1.4\ncertificado")
        matching_incapacity_id = self.create_incapacity(
            employee_id, support_path
        )
        completed_incapacity_id = create_incapacity_request(
            other_employee_id,
            "2026-11-04",
            "2026-11-06",
            3,
            "",
            "",
            "otro-certificado.pdf",
            str(support_path),
        )
        matching_service_id = create_employee_service_request(
            employee_id, "payslip", "", 10, 2026
        )
        completed_service_id = create_employee_service_request(
            other_employee_id, "payslip", "", 10, 2026
        )
        with connection_scope() as connection:
            for table, request_id in (
                ("permission_requests", matching_permission_id),
                ("permission_requests", completed_permission_id),
                ("incapacity_requests", matching_incapacity_id),
                ("incapacity_requests", completed_incapacity_id),
            ):
                connection.execute(
                    f"UPDATE {table} SET status = 'payroll_pending' "
                    "WHERE id = ?",
                    (request_id,),
                )
            for table, request_id in (
                ("permission_requests", completed_permission_id),
                ("incapacity_requests", completed_incapacity_id),
                ("employee_service_requests", completed_service_id),
            ):
                connection.execute(
                    f"UPDATE {table} SET status = 'completed' WHERE id = ?",
                    (request_id,),
                )
            connection.execute(
                "UPDATE employee_service_requests "
                "SET created_at = '2026-11-04 10:00:00' WHERE id IN (?, ?)",
                (matching_service_id, completed_service_id),
            )

        self.login("1111222233", "2233")
        filters = (
            "?empleado=9876543210&desde=2026-11-04&"
            "hasta=2026-11-05&estado=payroll_pending"
        )
        for endpoint, query in (
            ("/nomina/incapacidades", filters),
            (
                "/nomina/desprendibles",
                "?empleado=9876543210&desde=2026-11-04&"
                "hasta=2026-11-05&estado=pending",
            ),
        ):
            with self.subTest(endpoint=endpoint):
                response = self.client.get(endpoint + query)
                self.assertEqual(response.status_code, 200)
                self.assertIn(b"Empleado de prueba", response.data)
                self.assertNotIn(b"Otro empleado", response.data)
                self.assertIn(b"1 resultado", response.data)


    def test_payroll_summary_counts_only_incapacity_days_in_selected_week(self):
        employee_id = self.create_employee()
        self.create_payroll()
        support_path = Path(_temporary_directory.name) / "summary-support.pdf"
        support_path.write_bytes(b"%PDF-1.4\ncertificado")
        for start_date, end_date, duration_days in (
            ("2026-11-02", "2026-11-04", 3),
            ("2026-11-08", "2026-11-10", 3),
        ):
            create_incapacity_request(
                employee_id,
                start_date,
                end_date,
                duration_days,
                "",
                "",
                "certificado.pdf",
                str(support_path),
            )
        with connection_scope() as connection:
            connection.execute(
                "UPDATE incapacity_requests SET status = 'payroll_pending'"
            )

        self.login("1111222233", "2233")
        response = self.client.get("/nomina/resumen?semana=2026-W45")

        self.assertEqual(response.status_code, 200)
        self.assertIn(b"Empleado de prueba", response.data)
        self.assertIn(b"4 d\xc3\xadas", response.data)
        self.assertIn(b"summary-table", response.data)
        self.assertIn(b"D\xc3\xadas incapacidad", response.data)
        self.assertIn(b"Resumen de semana 45", response.data)
        self.assertIn("Descargar consolidado semanal".encode(), response.data)
        self.assertNotIn(b"Siigo", response.data)

        export = self.client.get(
            "/nomina/resumen?semana=2026-W45&formato=csv"
        )
        self.assertEqual(export.status_code, 200)
        self.assertIn(
            b'consolidado-novedades-2026-S45.csv',
            export.headers["Content-Disposition"].encode(),
        )
        self.assertIn(
            b"SECUENCIA,CODNOM,EMPLEADO,EMPRESA,CENTROCOSTO,"
            b"GRUPONOV,NOVEDAD,INICIO,FIN,VALOR,FECHA,ESTADO",
            export.data,
        )
        self.assertIn(b"LICENCIA DE", export.data)
        self.assertIn(b"Aprobada", export.data)
        self.assertEqual(
            self.client.get("/nomina/resumen?semana=2026-W54").status_code,
            400,
        )

    def test_admin_cannot_review_permissions(self):
        self.create_admin()
        self.login("123456789", "password-admin-segura")
        self.assertEqual(self.client.get("/th/permisos").status_code, 403)

    def test_employee_and_payroll_cannot_access_hr_reports(self):
        self.create_employee()
        self.create_payroll()
        self.login("9876543210", "3210")
        self.assertEqual(self.client.get("/th/reportes").status_code, 403)
        self.client.post("/logout", data={"csrf_token": self.csrf_token()})
        self.login("1111222233", "2233")
        self.assertEqual(self.client.get("/th/reportes").status_code, 403)

    def test_employee_cannot_open_admin_page(self):
        self.create_employee()
        self.login("9876543210", "3210")
        response = self.client.get("/admin/usuarios")
        self.assertEqual(response.status_code, 403)

    def test_outings_permission_lookup_endpoint_is_removed(self):
        response = self.client.get(
            "/api/integraciones/permisos-medicos/verificar"
        )
        self.assertEqual(response.status_code, 404)

    def test_login_is_blocked_after_five_failed_attempts(self):
        self.create_employee()
        for _ in range(5):
            response = self.login("9876543210", "incorrecta")
            self.assertEqual(response.status_code, 401)

        response = self.login("9876543210", "3210")
        self.assertEqual(response.status_code, 401)

    def test_post_without_csrf_token_is_rejected(self):
        response = self.client.post(
            "/login",
            data={"identifier": "123456789", "password": "no-importa"},
        )
        self.assertEqual(response.status_code, 400)

    def test_medical_appointment_requires_support(self):
        self.create_employee()
        self.login("9876543210", "3210")
        response = self.client.post(
            "/permisos",
            data={
                "csrf_token": self.csrf_token(),
                "requested_date": "2026-11-04",
                "start_time": "09:00",
                "end_time": "10:00",
                "reason_type": "Cita médica",
                "reason_detail": "Consulta médica",
                "employee_confirmation": "yes",
            },
        )
        self.assertEqual(response.status_code, 302)
        with connection_scope() as connection:
            count = connection.execute(
                "SELECT COUNT(*) FROM permission_requests"
            ).fetchone()[0]
        self.assertEqual(count, 0)

    def test_incapacity_requires_a_valid_certificate(self):
        self.create_employee()
        self.login("9876543210", "3210")
        base_data = {
            "csrf_token": self.csrf_token(),
            "start_date": "2026-11-04",
            "end_date": "2026-11-06",
            "health_provider": "EPS de prueba",
            "employee_confirmation": "yes",
        }
        response = self.client.post("/incapacidades", data=base_data)
        self.assertEqual(response.status_code, 302)

        invalid_data = dict(base_data)
        invalid_data["support"] = (
            BytesIO(b"contenido que no es PDF"),
            "certificado.pdf",
        )
        response = self.client.post(
            "/incapacidades",
            data=invalid_data,
            content_type="multipart/form-data",
        )
        self.assertEqual(response.status_code, 302)
        with connection_scope() as connection:
            count = connection.execute(
                "SELECT COUNT(*) FROM incapacity_requests"
            ).fetchone()[0]
        self.assertEqual(count, 0)

    def test_incapacity_rejects_end_date_before_start(self):
        self.create_employee()
        self.login("9876543210", "3210")
        response = self.client.post(
            "/incapacidades",
            data={
                "csrf_token": self.csrf_token(),
                "start_date": "2026-11-06",
                "end_date": "2026-11-04",
                "employee_confirmation": "yes",
                "support": (BytesIO(b"%PDF-1.4\nvalid"), "certificado.pdf"),
            },
            content_type="multipart/form-data",
        )
        self.assertEqual(response.status_code, 302)
        with connection_scope() as connection:
            count = connection.execute(
                "SELECT COUNT(*) FROM incapacity_requests"
            ).fetchone()[0]
        self.assertEqual(count, 0)

    def test_incapacity_flows_from_employee_to_th_and_payroll(self):
        employee_id = self.create_employee()
        self.create_th()
        payroll_id = self.create_payroll()
        self.login("9876543210", "3210")
        response = self.client.post(
            "/incapacidades",
            data={
                "csrf_token": self.csrf_token(),
                "start_date": "2026-11-04",
                "end_date": "2026-11-06",
                "health_provider": "EPS confidencial",
                "observations": "Dato confidencial de salud",
                "employee_confirmation": "yes",
                "support": (BytesIO(b"%PDF-1.4\ncertificado"), "certificado.pdf"),
            },
            content_type="multipart/form-data",
        )
        self.assertEqual(response.status_code, 302)
        with connection_scope() as connection:
            incapacity = connection.execute(
                "SELECT * FROM incapacity_requests"
            ).fetchone()
        request_id = incapacity["id"]
        self.assertEqual(incapacity["employee_id"], employee_id)
        self.assertEqual(incapacity["duration_days"], 3)
        self.assertEqual(incapacity["health_provider"], "EPS confidencial")
        self.assertTrue(Path(incapacity["support_path"]).is_file())

        employee_support = self.client.get(
            f"/incapacidades/{request_id}/soporte"
        )
        self.assertEqual(employee_support.status_code, 200)
        employee_support.close()
        self.assertEqual(
            self.client.get("/incapacidades").status_code, 200
        )

        self.client.post("/logout", data={"csrf_token": self.csrf_token()})
        self.login("1122334455", "4455")
        hr_response = self.client.get("/th/incapacidades")
        self.assertEqual(hr_response.status_code, 200)
        self.assertIn(b"EPS confidencial", hr_response.data)
        self.assertIn(b"Dato confidencial de salud", hr_response.data)
        self.assertIn(b"Descargar certificado confidencial", hr_response.data)
        hr_support = self.client.get(
            f"/incapacidades/{request_id}/soporte"
        )
        self.assertEqual(hr_support.status_code, 200)
        hr_support.close()
        response = self.client.post(
            f"/th/incapacidades/{request_id}/decision",
            data={
                "csrf_token": self.csrf_token(),
                "decision": "approve",
                "note": "Validada por TH",
            },
        )
        self.assertEqual(response.status_code, 302)
        with connection_scope() as connection:
            status = connection.execute(
                "SELECT status FROM incapacity_requests WHERE id = ?",
                (request_id,),
            ).fetchone()["status"]
        self.assertEqual(status, "payroll_pending")

        self.client.post("/logout", data={"csrf_token": self.csrf_token()})
        self.login("1111222233", "2233")
        payroll_response = self.client.get("/nomina/incapacidades")
        self.assertEqual(payroll_response.status_code, 200)
        self.assertIn(b"4 nov. 2026", payroll_response.data)
        self.assertIn(b"3 d\xc3\xadas", payroll_response.data)
        self.assertIn(b"Vista previa del certificado m\xc3\xa9dico", payroll_response.data)
        self.assertNotIn(b"EPS confidencial", payroll_response.data)
        self.assertNotIn(b"Dato confidencial de salud", payroll_response.data)
        self.assertNotIn(b"certificado-incapacidad.pdf", payroll_response.data)
        preview = self.client.get(
            f"/incapacidades/{request_id}/soporte"
        )
        self.assertEqual(preview.status_code, 200)
        self.assertEqual(preview.mimetype, "application/pdf")
        self.assertIn("inline", preview.headers["Content-Disposition"])
        self.assertIn("no-store", preview.headers["Cache-Control"])
        preview.close()
        response = self.client.post(
            f"/nomina/incapacidades/{request_id}/procesar",
            data={
                "csrf_token": self.csrf_token(),
                "note": "Procesada por nómina",
            },
        )
        self.assertEqual(response.status_code, 302)
        with connection_scope() as connection:
            incapacity = connection.execute(
                """
                SELECT status, payroll_processor_id, payroll_note
                FROM incapacity_requests WHERE id = ?
                """,
                (request_id,),
            ).fetchone()
        self.assertEqual(incapacity["status"], "completed")
        self.assertEqual(incapacity["payroll_processor_id"], payroll_id)
        self.assertEqual(incapacity["payroll_note"], "Procesada por nómina")

    def test_payroll_cannot_preview_incapacity_before_th_approval(self):
        employee_id = self.create_employee()
        self.create_payroll()
        support_path = Path(_temporary_directory.name) / "pending.pdf"
        support_path.write_bytes(b"%PDF-1.4\ncertificado")
        request_id = self.create_incapacity(employee_id, support_path)
        self.login("1111222233", "2233")
        response = self.client.get(
            f"/incapacidades/{request_id}/soporte"
        )
        self.assertEqual(response.status_code, 404)

    def test_th_can_reject_incapacity_and_employee_cannot_open_hr_queue(self):
        employee_id = self.create_employee()
        self.create_th()
        other_employee_id = create_user(
            "1212121212",
            "Otro empleado",
            "employee",
            generate_password_hash("1212"),
        )
        support_path = Path(_temporary_directory.name) / "reject.pdf"
        support_path.write_bytes(b"%PDF-1.4\ncertificado")
        request_id = self.create_incapacity(employee_id, support_path)
        self.login("9876543210", "3210")
        self.assertEqual(self.client.get("/th/incapacidades").status_code, 403)
        self.client.post("/logout", data={"csrf_token": self.csrf_token()})
        self.login("1212121212", "1212")
        self.assertEqual(
            self.client.get(f"/incapacidades/{request_id}/soporte").status_code,
            404,
        )
        self.client.post("/logout", data={"csrf_token": self.csrf_token()})
        self.login("1122334455", "4455")
        response = self.client.post(
            f"/th/incapacidades/{request_id}/decision",
            data={
                "csrf_token": self.csrf_token(),
                "decision": "reject",
                "note": "Certificado ilegible",
            },
        )
        self.assertEqual(response.status_code, 302)
        with connection_scope() as connection:
            status = connection.execute(
                "SELECT status FROM incapacity_requests WHERE id = ?",
                (request_id,),
            ).fetchone()["status"]
        self.assertEqual(status, "rejected")
        self.assertNotEqual(employee_id, other_employee_id)

    def test_hr_reports_filter_and_export_without_medical_details(self):
        employee_id = create_user(
            "9876543210",
            "=Empleado de prueba",
            "employee",
            generate_password_hash("3210"),
            "Producción",
        )
        self.create_th()
        create_permission_request(
            employee_id,
            "2026-11-04",
            "09:00",
            "10:00",
            1.0,
            "Cita médica",
            "Detalle clínico que no debe salir",
            "certificado.pdf",
            str(Path(_temporary_directory.name) / "permission.pdf"),
        )
        support_path = Path(_temporary_directory.name) / "report-incapacity.pdf"
        support_path.write_bytes(b"%PDF-1.4\ncertificado")
        self.create_incapacity(employee_id, support_path)
        self.login("1122334455", "4455")

        filtered = self.client.get(
            "/th/reportes?desde=2026-11-05&hasta=2026-11-05&tipo=incapacidades"
        )
        self.assertEqual(filtered.status_code, 200)
        self.assertIn(b"Incapacidades", filtered.data)
        self.assertIn(b"Empleado de prueba", filtered.data)
        self.assertNotIn(b"Detalle cl", filtered.data)
        self.assertNotIn(b"certificado.pdf", filtered.data)

        exported = self.client.get(
            "/th/reportes?desde=2026-11-04&hasta=2026-11-04"
            "&tipo=todos&estado=todos&formato=csv"
        )
        self.assertEqual(exported.status_code, 200)
        self.assertIn("text/csv", exported.content_type)
        self.assertTrue(exported.data.startswith(b"\xef\xbb\xbf"))
        self.assertIn(b"'=Empleado de prueba", exported.data)
        self.assertIn(b"Permiso", exported.data)
        self.assertIn(b"Incapacidad", exported.data)
        self.assertNotIn(b"Detalle cl", exported.data)
        self.assertNotIn(b"certificado.pdf", exported.data)
        self.assertNotIn(b"Observaci", exported.data)

    def test_hr_report_rejects_invalid_date_range_and_filters(self):
        self.create_th()
        self.login("1122334455", "4455")
        self.assertEqual(
            self.client.get(
                "/th/reportes?desde=2026-11-06&hasta=2026-11-04"
            ).status_code,
            400,
        )
        self.assertEqual(
            self.client.get("/th/reportes?tipo=usuarios").status_code,
            400,
        )

    def test_permission_flows_from_employee_to_hr_and_payroll(self):
        self.create_th()
        employee_id = self.create_employee()
        manager_id = create_user(
            "2222333344",
            "Jefe de Producción",
            "employee",
            generate_password_hash("3344"),
            "Jefatura",
        )
        update_area_manager_areas(manager_id, {"Producción"})
        payroll_id = self.create_payroll()
        self.login("9876543210", "3210")
        response = self.client.post(
            "/permisos",
            data={
                "csrf_token": self.csrf_token(),
                "requested_date": "2026-11-04",
                "start_time": "09:00",
                "end_time": "10:30",
                "reason_type": "Cita médica",
                "reason_detail": "Consulta de control",
                "employee_confirmation": "yes",
                "support": (BytesIO(b"%PDF-1.4\nprueba"), "certificado.pdf"),
            },
            content_type="multipart/form-data",
        )
        self.assertEqual(response.status_code, 302)
        with connection_scope() as connection:
            permission = connection.execute(
                "SELECT * FROM permission_requests"
            ).fetchone()
        self.assertEqual(permission["employee_id"], employee_id)
        self.assertEqual(permission["duration_hours"], 1.5)
        self.assertTrue(Path(permission["support_path"]).is_file())
        request_id = permission["id"]

        support_response = self.client.get(
            f"/permisos/{request_id}/soporte"
        )
        self.assertEqual(support_response.status_code, 200)
        support_response.close()

        self.client.post("/logout", data={"csrf_token": self.csrf_token()})
        self.login("1122334455", "4455")
        hr_response = self.client.get("/th/permisos")
        self.assertEqual(hr_response.status_code, 200)
        self.assertIn("Consulta de control".encode(), hr_response.data)
        self.assertIn("Producción".encode(), hr_response.data)
        response = self.client.post(
            f"/th/permisos/{request_id}/preaprobar",
            data={
                "csrf_token": self.csrf_token(),
                "manager_id": str(manager_id),
                "note": "Preaprobado por TH",
            },
        )
        self.assertEqual(response.status_code, 302)
        with connection_scope() as connection:
            permission = connection.execute(
                "SELECT status, review_stage, assigned_manager_id "
                "FROM permission_requests WHERE id = ?",
                (request_id,),
            ).fetchone()
        self.assertEqual(permission["status"], "pending")
        self.assertEqual(permission["review_stage"], "manager")
        self.assertEqual(permission["assigned_manager_id"], manager_id)

        self.client.post("/logout", data={"csrf_token": self.csrf_token()})
        self.login("2222333344", "3344")
        manager_queue = self.client.get("/jefe/permisos")
        self.assertEqual(manager_queue.status_code, 200)
        self.assertIn("Jefe de Producción".encode(), manager_queue.data)
        response = self.client.post(
            f"/jefe/permisos/{request_id}/decision",
            data={
                "csrf_token": self.csrf_token(),
                "decision": "approve",
                "note": "Autorizado por jefatura",
            },
        )
        self.assertEqual(response.status_code, 302)

        self.client.post("/logout", data={"csrf_token": self.csrf_token()})
        self.login("1122334455", "4455")
        hr_response = self.client.get("/th/permisos")
        self.assertEqual(hr_response.status_code, 200)
        self.assertIn("Aprobó".encode(), hr_response.data)
        response = self.client.post(
            f"/th/permisos/{request_id}/decision",
            data={
                "csrf_token": self.csrf_token(),
                "decision": "approve",
                "payroll_discount": "yes",
                "note": "Autorizado finalmente",
                "hr_signature_name": "Otro formato",
                "hr_signature_confirmation": "yes",
            },
        )
        self.assertEqual(response.status_code, 302)
        with connection_scope() as connection:
            permission = connection.execute(
                "SELECT status, review_stage, payroll_discount, hr_signature_name "
                "FROM permission_requests WHERE id = ?",
                (request_id,),
            ).fetchone()
        self.assertEqual(permission["status"], "payroll_pending")
        self.assertEqual(permission["review_stage"], "th_final")
        self.assertEqual(permission["payroll_discount"], 1)
        self.assertEqual(permission["hr_signature_name"], "Talento H.")

        self.client.post("/logout", data={"csrf_token": self.csrf_token()})
        self.login("1111222233", "2233")
        response = self.client.get("/nomina/permisos")
        self.assertEqual(response.status_code, 200)
        self.assertIn(b"Vista previa del soporte", response.data)
        summary = self.client.get("/nomina/resumen?semana=2026-W45")
        self.assertEqual(summary.status_code, 200)
        self.assertIn("Cita médica".encode(), summary.data)
        self.assertIn("Consulta de control".encode(), summary.data)
        permission_preview = self.client.get(
            f"/permisos/{request_id}/soporte"
        )
        self.assertEqual(permission_preview.status_code, 200)
        permission_preview.close()
        response = self.client.post(
            f"/nomina/permisos/{request_id}/procesar",
            data={"csrf_token": self.csrf_token(), "note": "Incluido en nómina"},
        )
        self.assertEqual(response.status_code, 404)

    def test_employee_cannot_view_hr_permission_queue(self):
        self.create_employee()
        self.login("9876543210", "3210")
        self.assertEqual(self.client.get("/th/permisos").status_code, 403)

    def test_manager_rejection_closes_request_without_returning_to_th(self):
        self.create_th()
        employee_id = self.create_employee()
        manager_id = create_user(
            "2222333344",
            "Jefe de Producción",
            "employee",
            generate_password_hash("3344"),
            "Jefatura",
        )
        other_manager_id = create_user(
            "3333444455",
            "Otro jefe",
            "employee",
            generate_password_hash("4455"),
            "Otra área",
        )
        update_area_manager_areas(manager_id, {"Producción"})
        request_id = create_permission_request(
            employee_id,
            "2026-11-04",
            "09:00",
            "10:00",
            1.0,
            "Personal",
            "Asunto personal",
            None,
            None,
        )

        self.login("3333444455", "4455")
        self.assertEqual(self.client.get("/jefe/permisos").status_code, 403)

        self.client.post("/logout", data={"csrf_token": self.csrf_token()})
        self.login("1122334455", "4455")
        preapproval = self.client.post(
            f"/th/permisos/{request_id}/preaprobar",
            data={
                "csrf_token": self.csrf_token(),
                "manager_id": str(manager_id),
            },
        )
        self.assertEqual(preapproval.status_code, 302)

        blocked_final = self.client.post(
            f"/th/permisos/{request_id}/decision",
            data={
                "csrf_token": self.csrf_token(),
                "decision": "reject",
                "note": "Debe esperar respuesta del jefe",
                "hr_signature_confirmation": "yes",
            },
        )
        self.assertEqual(blocked_final.status_code, 302)
        with connection_scope() as connection:
            stage = connection.execute(
                "SELECT review_stage FROM permission_requests WHERE id = ?",
                (request_id,),
            ).fetchone()["review_stage"]
        self.assertEqual(stage, "manager")

        self.client.post("/logout", data={"csrf_token": self.csrf_token()})
        self.login("2222333344", "3344")
        response = self.client.post(
            f"/jefe/permisos/{request_id}/decision",
            data={
                "csrf_token": self.csrf_token(),
                "decision": "reject",
                "note": "La jefatura no autorizó el permiso.",
            },
        )
        self.assertEqual(response.status_code, 302)
        self.assertEqual(self.client.get("/jefe/permisos").status_code, 200)
        with connection_scope() as connection:
            permission = connection.execute(
                "SELECT status, review_stage, manager_decision, manager_note, "
                "hr_reviewed_at "
                "FROM permission_requests WHERE id = ?",
                (request_id,),
            ).fetchone()
        self.assertEqual(permission["status"], "rejected")
        self.assertEqual(permission["review_stage"], "manager")
        self.assertEqual(permission["manager_decision"], "reject")
        self.assertEqual(
            permission["manager_note"],
            "La jefatura no autorizó el permiso.",
        )
        self.assertIsNone(permission["hr_reviewed_at"])
        self.assertNotEqual(manager_id, other_manager_id)

        self.client.post("/logout", data={"csrf_token": self.csrf_token()})
        self.login("1122334455", "4455")
        self.client.post(
            f"/th/permisos/{request_id}/decision",
            data={
                "csrf_token": self.csrf_token(),
                "decision": "approve",
                "payroll_discount": "no",
                "hr_signature_confirmation": "yes",
            },
        )
        with connection_scope() as connection:
            status = connection.execute(
                "SELECT status FROM permission_requests WHERE id = ?",
                (request_id,),
            ).fetchone()["status"]
        self.assertEqual(status, "rejected")

    def test_permission_reject_requires_reason_and_keeps_out_of_payroll(self):
        self.create_th()
        create_user(
            "9876543210",
            "Empleado de prueba",
            "employee",
            generate_password_hash("3210"),
            "Administración",
        )
        self.login("9876543210", "3210")
        self.client.post(
            "/permisos",
            data={
                "csrf_token": self.csrf_token(),
                "requested_date": "2026-11-04",
                "start_time": "09:00",
                "end_time": "10:00",
                "reason_type": "Personal",
                "reason_detail": "Asunto personal",
                "employee_confirmation": "yes",
            },
        )
        with connection_scope() as connection:
            request_id = connection.execute(
                "SELECT id FROM permission_requests"
            ).fetchone()["id"]
        self.client.post("/logout", data={"csrf_token": self.csrf_token()})
        self.login("1122334455", "4455")
        self.client.post(
            f"/th/permisos/{request_id}/decision",
            data={
                "csrf_token": self.csrf_token(),
                "decision": "reject",
                "note": "No autorizado",
                "hr_signature_name": "Personal de Talento Humano",
                "hr_signature_confirmation": "yes",
            },
        )
        with connection_scope() as connection:
            permission = connection.execute(
                "SELECT status, payroll_discount FROM permission_requests WHERE id = ?",
                (request_id,),
            ).fetchone()
        self.assertEqual(permission["status"], "rejected")
        self.assertIsNone(permission["payroll_discount"])

    def test_employee_can_request_labor_certificate_and_payslip(self):
        employee_id = self.create_employee()
        self.login("9876543210", "3210")

        for request_data in (
            {
                "request_type": "labor_certificate",
                "purpose": "Trámite bancario",
                "employee_confirmation": "yes",
            },
            {
                "request_type": "payslip",
                "payroll_month": "10",
                "payroll_year": "2026",
                "employee_confirmation": "yes",
            },
        ):
            response = self.client.post(
                "/solicitudes",
                data={"csrf_token": self.csrf_token(), **request_data},
            )
            self.assertEqual(response.status_code, 302)

        with connection_scope() as connection:
            requests = connection.execute(
                """
                SELECT employee_id, request_type, purpose, payroll_month,
                       payroll_year, status
                FROM employee_service_requests
                ORDER BY id
                """
            ).fetchall()
        self.assertEqual(len(requests), 2)
        self.assertEqual(requests[0]["employee_id"], employee_id)
        self.assertEqual(requests[0]["request_type"], "labor_certificate")
        self.assertEqual(requests[0]["purpose"], "Trámite bancario")
        self.assertEqual(requests[0]["status"], "pending")
        self.assertEqual(requests[1]["request_type"], "payslip")
        self.assertEqual(requests[1]["payroll_month"], 10)
        self.assertEqual(requests[1]["payroll_year"], 2026)
        self.assertEqual(self.client.get("/solicitudes").status_code, 200)

    def test_employee_service_requests_route_to_responsible_roles(self):
        employee_id = self.create_employee()
        self.create_th()
        payroll_id = self.create_payroll()
        self.login("9876543210", "3210")
        for request_data in (
            {
                "request_type": "labor_certificate",
                "purpose": "Trámite bancario",
                "employee_confirmation": "yes",
            },
            {
                "request_type": "payslip",
                "payroll_month": "10",
                "payroll_year": "2026",
                "employee_confirmation": "yes",
            },
        ):
            self.client.post(
                "/solicitudes",
                data={"csrf_token": self.csrf_token(), **request_data},
            )
        with connection_scope() as connection:
            requests = connection.execute(
                "SELECT id, request_type FROM employee_service_requests "
                "ORDER BY id"
            ).fetchall()
        certificate_id, payslip_id = requests[0]["id"], requests[1]["id"]
        self.assertEqual(
            self.client.get(
                f"/solicitudes/{certificate_id}/documento"
            ).status_code,
            404,
        )
        self.assertEqual(self.client.get("/th/solicitudes").status_code, 403)

        self.client.post("/logout", data={"csrf_token": self.csrf_token()})
        self.login("1122334455", "4455")
        certificate_queue = self.client.get("/th/solicitudes")
        self.assertEqual(certificate_queue.status_code, 200)
        self.assertIn(b"Tr\xc3\xa1mite bancario", certificate_queue.data)
        self.assertEqual(self.client.get("/nomina/desprendibles").status_code, 403)
        self.assertEqual(
            self.client.post(
                f"/solicitudes/{payslip_id}/atender",
                data={
                    "csrf_token": self.csrf_token(),
                    "document": (BytesIO(b"%PDF-1.4\nwrong queue"), "wrong.pdf"),
                },
                content_type="multipart/form-data",
            ).status_code,
            404,
        )
        response = self.client.post(
            f"/solicitudes/{certificate_id}/atender",
            data={
                "csrf_token": self.csrf_token(),
                "note": "Documento emitido",
                "document": (BytesIO(b"%PDF-1.4\ncertificacion"), "certificacion.pdf"),
            },
            content_type="multipart/form-data",
        )
        self.assertEqual(response.status_code, 302)
        with connection_scope() as connection:
            certificate = connection.execute(
                "SELECT status, processor_id, document_path "
                "FROM employee_service_requests WHERE id = ?",
                (certificate_id,),
            ).fetchone()
        self.assertEqual(certificate["status"], "completed")
        self.assertTrue(Path(certificate["document_path"]).is_file())
        self.assertNotEqual(certificate["processor_id"], employee_id)
        staff_document = self.client.get(
            f"/solicitudes/{certificate_id}/documento"
        )
        self.assertEqual(staff_document.status_code, 200)
        self.assertEqual(
            staff_document.headers["Cache-Control"], "private, no-store"
        )
        staff_document.close()

        self.client.post("/logout", data={"csrf_token": self.csrf_token()})
        self.login("9876543210", "3210")
        employee_document = self.client.get(
            f"/solicitudes/{certificate_id}/documento"
        )
        self.assertEqual(employee_document.status_code, 200)
        employee_document.close()
        other_employee = create_user(
            "1231231234",
            "Otro empleado",
            "employee",
            generate_password_hash("1234"),
            "Administración",
        )
        self.assertNotEqual(other_employee, employee_id)
        self.client.post("/logout", data={"csrf_token": self.csrf_token()})
        self.login("1231231234", "1234")
        self.assertEqual(
            self.client.get(
                f"/solicitudes/{certificate_id}/documento"
            ).status_code,
            404,
        )
        self.assertEqual(self.client.get("/nomina/desprendibles").status_code, 403)

        self.client.post("/logout", data={"csrf_token": self.csrf_token()})
        self.login("1111222233", "2233")
        self.assertEqual(self.client.get("/th/solicitudes").status_code, 403)
        self.assertEqual(self.client.get("/nomina/desprendibles").status_code, 200)
        response = self.client.post(
            f"/solicitudes/{payslip_id}/atender",
            data={
                "csrf_token": self.csrf_token(),
                "document": (BytesIO(b"%PDF-1.4\npayslip"), "desprendible.pdf"),
            },
            content_type="multipart/form-data",
        )
        self.assertEqual(response.status_code, 302)
        with connection_scope() as connection:
            payslip = connection.execute(
                "SELECT status, processor_id FROM employee_service_requests "
                "WHERE id = ?",
                (payslip_id,),
            ).fetchone()
        self.assertEqual(payslip["status"], "completed")
        self.assertEqual(payslip["processor_id"], payroll_id)

    def test_employee_service_request_requires_valid_period_and_pdf(self):
        self.create_employee()
        self.login("9876543210", "3210")
        response = self.client.post(
            "/solicitudes",
            data={
                "csrf_token": self.csrf_token(),
                "request_type": "payslip",
                "payroll_month": "13",
                "payroll_year": "2026",
                "employee_confirmation": "yes",
            },
        )
        self.assertEqual(response.status_code, 302)
        with connection_scope() as connection:
            self.assertEqual(
                connection.execute(
                    "SELECT COUNT(*) FROM employee_service_requests"
                ).fetchone()[0],
                0,
            )

        self.create_th()
        self.client.post(
            "/solicitudes",
            data={
                "csrf_token": self.csrf_token(),
                "request_type": "labor_certificate",
                "employee_confirmation": "yes",
            },
        )
        with connection_scope() as connection:
            request_id = connection.execute(
                "SELECT id FROM employee_service_requests"
            ).fetchone()["id"]
        self.client.post("/logout", data={"csrf_token": self.csrf_token()})
        self.login("1122334455", "4455")
        response = self.client.post(
            f"/solicitudes/{request_id}/atender",
            data={
                "csrf_token": self.csrf_token(),
                "document": (BytesIO(b"not a pdf"), "documento.pdf"),
            },
            content_type="multipart/form-data",
        )
        self.assertEqual(response.status_code, 302)
        with connection_scope() as connection:
            request_row = connection.execute(
                "SELECT status, document_path FROM employee_service_requests "
                "WHERE id = ?",
                (request_id,),
            ).fetchone()
        self.assertEqual(request_row["status"], "pending")
        self.assertIsNone(request_row["document_path"])


if __name__ == "__main__":
    unittest.main()
