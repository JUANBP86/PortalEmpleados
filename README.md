# Portal interno de Talento Humano

Portal independiente para centralizar accesos a los módulos de Talento Humano. El módulo existente `capa` no se modifica; el portal lo abre mediante un enlace configurable.

## Estructura de la aplicación

- `app.py` conserva el punto de entrada usado para iniciar el servidor y crear el primer administrador.
- `portal/application.py` configura Flask, sesiones, filtros y utilidades compartidas.
- `portal/routes/` agrupa las rutas por área: panel, reportes, autenticación, administración, empleados, Talento Humano, Nómina y errores.

## Instalación en Windows

Desde PowerShell, en `D:\juan\talento humano`:

```powershell
py -m venv .venv
.\.venv\Scripts\python.exe -m pip install -r requirements.txt
Copy-Item .env.example .env
```

Genere una clave secreta:

```powershell
.\.venv\Scripts\python.exe -c "import secrets; print(secrets.token_hex(32))"
```

Copie el resultado en `PORTAL_SECRET_KEY` dentro de `.env`. Ajuste `SALIDAS_URL` y `CAPACITACION_URL` para que apunten a las direcciones que pueden abrir los usuarios desde sus equipos; `localhost` solo funciona en el mismo computador donde se ejecutan los módulos.
Configure también `PORTAL_DATABASE_URL` con la URL de conexión PostgreSQL proporcionada por quien administra la base. No comparta ni suba `.env` al repositorio. El portal requiere PostgreSQL; `PORTAL_DB_PATH` se usa solo para pruebas y migración.

El portal escucha por defecto en el puerto `8510`. Para cambiarlo, edite `PORTAL_PORT` en `.env`.
También puede iniciarlo con doble clic en `iniciar.bat`; si ya está activo, abrirá el portal en el navegador en vez de iniciar una segunda instancia.
Para iniciar a la vez la instancia interna y la restringida a empleados, ejecute `iniciar_ambas.bat`. Abre la instancia interna en el puerto `8510` y la de empleados en `127.0.0.1:8511` por defecto; esta última queda accesible solo desde un proxy inverso en el mismo servidor.

> **⚠ No borre `instance/portal_employee_secret.txt`**
> El lanzador genera automáticamente una clave aleatoria para la instancia de empleados y la guarda en ese archivo. Si lo elimina, se genera una clave nueva y todas las sesiones activas de empleados quedan inválidas (todos los usuarios tendrán que volver a iniciar sesión). El archivo está excluido de Git para que cada instalación tenga su propia clave independiente.

## Migrar los datos existentes a PostgreSQL

Antes de migrar, configure la conexión en `.env` y haga un respaldo de `instance/portal_th.db`. La base PostgreSQL de destino debe estar vacía; la migración se detiene si encuentra registros para evitar duplicados. Ejecute:

```powershell
.\.venv\Scripts\python.exe .\migrate_portal_db.py
```

Opcionalmente, indique una ruta SQLite distinta:

```powershell
.\.venv\Scripts\python.exe .\migrate_portal_db.py .\instance\portal_th.db
```

El comando migra usuarios, intentos de inicio de sesión, permisos, incapacidades y solicitudes laborales. Los documentos adjuntos continúan como archivos en el servidor, no dentro de PostgreSQL; al cambiar de servidor, copie también las carpetas de archivos de `instance` y ajuste las rutas configuradas.

El módulo de capacitación es independiente y no se cambia: conserva su almacenamiento actual.

## Primer acceso

Cree la cuenta administradora; este comando también crea la base de datos:

```powershell
.\.venv\Scripts\python.exe .\app.py crear-admin
```

La contraseña administrativa se define durante la creación y debe tener al menos 6 caracteres. Inicie el portal con `.\iniciar.ps1` e ingrese al panel de administración para crear las cuentas de los empleados.

Las cuentas con acceso únicamente al módulo **Empleado** ingresan con cédula; su contraseña temporal son los últimos cuatro dígitos. Las cuentas con acceso a **Administración**, **Talento Humano** o **Nómina** ingresan con correo corporativo y una contraseña temporal definida por Administración. En ambos casos, el portal exige cambiarla en el primer ingreso. Para crear el primer administrador, `crear-admin` solicita correo corporativo y contraseña temporal.

Si la cédula ya pertenece a una cuenta activa y no hay otro administrador disponible, convierta esa cuenta existente en administradora sin duplicarla:

```powershell
.\.venv\Scripts\python.exe .\app.py promover-admin-existente
```

El comando conserva los módulos que ya tenía la cuenta, agrega Administración y solicita correo corporativo y contraseña temporal. La contraseña deberá cambiarse al ingresar.

Al actualizar una instalación existente, la base agrega el campo de correo sin eliminar usuarios ni solicitudes. Antes de iniciar sesión, configura el acceso del administrador existente con su correo corporativo y una contraseña temporal:

```powershell
.\.venv\Scripts\python.exe .\app.py configurar-acceso-interno
```

Después, ese administrador puede asignar correo desde **Usuarios del portal** a las cuentas internas existentes y definirles una contraseña temporal, que deberán cambiar al ingresar. Al habilitar acceso interno a una cuenta de empleado existente, también se solicita un correo corporativo y una contraseña temporal. Los empleados que solo tienen acceso al módulo Empleado continúan usando su cédula. El portal almacena contraseñas con hash, no en texto plano, y limita los intentos fallidos por identificador y dirección de red.

Los administradores también pueden restablecer la contraseña de una cuenta desde **Usuarios del portal**. La contraseña nueva se guarda con hash y el usuario deberá cambiarla al iniciar sesión.

**Advertencia de seguridad:** los últimos cuatro dígitos de la cédula son fáciles de adivinar y solo se usan para el primer ingreso de empleados exclusivos. El control de intentos reduce intentos automatizados, pero no reemplaza MFA o inicio de sesión corporativo. No exponga el portal a Internet con esta política. Para uso en red empresarial, configure HTTPS y establezca `PORTAL_COOKIE_SECURE=true`.

## Instancia pública solo para empleados

`PORTAL_EMPLOYEE_ONLY=true` activa una lista permitida dentro de la aplicación: solo quedan disponibles el inicio/cierre de sesión, cambio de contraseña, dashboard, permisos, incapacidades, solicitudes y sus archivos propios. También rechaza el inicio de sesión de cuentas Admin, TH y Nómina, invalida sus sesiones existentes y responde 404 en las demás rutas.

Actívelo únicamente en una instancia pública separada. Mantenga la instancia interna completa con `PORTAL_EMPLOYEE_ONLY=false` en otro puerto; ambas pueden usar la misma base y carpetas de archivos.

### Requisitos del proxy inverso

La instancia de empleados escucha en `127.0.0.1:8511` — solo acepta conexiones locales. El proxy HTTPS **debe estar en el mismo servidor**. Configuración mínima recomendada:

- El proxy expone HTTPS al exterior y reenvía el tráfico a `http://127.0.0.1:8511`.
- Bloquear la ruta `/solicitudes/<id>/atender` (corresponde a TH/Nómina, no a empleados).
- Permitir solo `/`, `/login`, `/logout`, `/cuenta/contrasena`, `/permisos`, `/incapacidades`, `/solicitudes`, `/static/` y sus subrutas.
- Establecer `PORTAL_COOKIE_SECURE=true` en el entorno de la instancia de empleados.

Si el proxy está en otro equipo, configure `PORTAL_HOST` en el lanzador y restrinja el puerto `8511` al proxy con el firewall. No publique directamente los puertos del portal ni PostgreSQL.

### Clave de sesión de la instancia de empleados

El lanzador (`iniciar_ambas.bat`) genera una clave aleatoria la primera vez y la guarda en `instance/portal_employee_secret.txt`.

> **⚠ No borre ese archivo mientras la instancia esté en uso.** Si se elimina, el lanzador genera una clave nueva y todas las sesiones activas quedan inválidas — todos los empleados deberán volver a iniciar sesión.

El archivo está excluido de Git (`.gitignore`) para que cada instalación tenga su propia clave independiente. Inclúyalo en sus respaldos del servidor junto con la base de datos y los archivos de `instance/`.

El modo empleado no reemplaza contraseñas temporales aleatorias, MFA ni las restricciones de red.

## Módulos conectados

- **Control de salidas:** `SALIDAS_URL` (por defecto `http://localhost:8501/salidas`).
- **Capacitación:** `CAPACITACION_URL` (por defecto `http://localhost:8502`).

Si un enlace no está configurado con una URL HTTP o HTTPS, el portal lo mostrará como pendiente de configuración. Configure las direcciones del servidor interno en `.env` antes de distribuir el acceso.

**Bienestar** es una sección dentro de Talento Humano, accesible para las cuentas de Talento Humano y Administración. Aparece en la navegación lateral de TH y como acceso en el inicio de Administración; no agrega una tarjeta independiente al selector ni requiere un rol o tabla nuevos.

Los usuarios y registros del portal viven en PostgreSQL, configurado mediante `PORTAL_DATABASE_URL`. Los adjuntos permanecen en `instance/soportes_permisos`, `instance/soportes_incapacidades` y `instance/documentos_solicitudes`; respalde tanto la base de datos como esos archivos, que contienen información personal sensible. La capacitación mantiene su base separada.

El inicio de sesión protege el portal, pero los módulos enlazados mantienen su propio acceso. Este portal no crea inicio de sesión único ni impide que alguien abra directamente una URL de módulo; cada sistema debe proteger sus propias rutas si requiere acceso restringido.

## Solicitudes de permisos

- Los empleados crean solicitudes con fecha, horas y motivo; la duración se calcula a partir del horario.
- Si el motivo es una cita médica, se exige constancia o certificado en PDF, JPG o PNG (máximo 9 MB). Los soportes se guardan en `instance/soportes_permisos` con nombre aleatorio. Pueden consultarlos el empleado solicitante, Talento Humano y Nómina después de la aprobación final.
- En las áreas configuradas con aprobación de jefatura, el flujo es: empleado solicita → TH preaprueba y envía al jefe inmediato → el jefe aprueba o rechaza. Si aprueba, vuelve a TH para la decisión final; si rechaza, la solicitud queda cerrada como rechazada. Para las demás áreas, TH revisa directamente.
- Al aprobar finalmente, TH debe indicar manualmente si es descontable; el sistema no calcula descuentos y deja la solicitud aprobada disponible para el consolidado de Nómina.
- Las cuentas de Nómina no aprueban ni procesan permisos individualmente: consultan la bandeja de permisos aprobados, el consolidado semanal, el motivo y detalle de cada permiso, y los soportes adjuntos. También pueden exportar las novedades.
- Las bandejas de TH y Nómina permiten filtrar por nombre o cédula, rango de fechas y estado; Nómina puede consultar también los registros ya procesados.
- Desde la administración, al crear una cuenta se solicitan nombre completo, cédula, área o proceso y tipo de cuenta: **Admin**, **Empleado**, **Nómina** o **Talento Humano (TH)**. Las cuentas con módulos internos requieren correo corporativo para ingresar y una contraseña temporal manual, que se debe cambiar al primer ingreso; los empleados exclusivos ingresan con cédula y los últimos cuatro dígitos como contraseña temporal. El correo personal registrado en Trabajadores es solo de contacto y no sirve para iniciar sesión. Admin gestiona usuarios; TH aprueba permisos; Nómina consulta los aprobados y sus soportes; Empleado solicita permisos. Los campos se agregan automáticamente a la base existente; se conservan los usuarios y solicitudes.
- El módulo **Trabajadores** está disponible para Admin y Talento Humano y consulta la misma tabla de usuarios del portal. Permite buscar, consultar la ficha completa y editar a todas las personas con cuenta; al crear un trabajador también crea una cuenta de Empleado con cédula y últimos cuatro dígitos como contraseña temporal, que se debe cambiar al ingresar. Incluye cédula, nombre, cargo, área, fecha de ingreso, tipo de contrato (término fijo o indefinido, obra o labor, prestación de servicios, aprendizaje, ocasional o transitorio, u otro), fecha de vencimiento opcional, salario mensual opcional en COP, estado, teléfono, correo personal, EPS, entidad de pensión y entidad de cesantías. La fecha de vencimiento se admite para cualquier modalidad y no puede ser anterior a la fecha de ingreso. Para trabajadores activos, el listado y el perfil muestran una alerta amarilla cuando el contrato vence hoy o dentro de los próximos 15 días. Marcar un trabajador como inactivo también bloquea su acceso al portal. El correo corporativo de las cuentas internas se administra desde Usuarios del portal.
- La ficha del trabajador incluye un expediente documental con 13 carpetas predefinidas. Admin y TH pueden cargar y descargar archivos PDF, JPG y PNG de hasta 9 MB; la carpeta **Otros exámenes médicos** también está restringida a esos dos módulos. Los archivos se guardan fuera de `static`, en la ruta indicada por `PORTAL_WORKER_DOCUMENTS_DIR` (por defecto `instance/documentos_trabajadores`); la base de datos almacena solo sus metadatos. Para usar una NAS, configure esa variable con la ruta compartida, por ejemplo `\\SERVIDOR\RRHH\Expedientes`, y conceda permisos de lectura y escritura a la cuenta de Windows que ejecuta el portal. Si la NAS no está disponible, puede probar con la carpeta local predeterminada. Al cambiar de almacenamiento, copie la estructura de carpetas conservando los nombres y archivos.
- Nómina puede descargar el consolidado semanal de permisos e incapacidades en CSV con las columnas del aplicativo biométrico: `SECUENCIA`, `CODNOM`, `EMPLEADO`, `EMPRESA`, `CENTROCOSTO`, `GRUPONOV`, `NOVEDAD`, `INICIO`, `FIN`, `VALOR`, `FECHA` y `ESTADO`.
- Las cuentas desactivadas pueden reactivarse desde la tabla de usuarios.

El estado y la decisión de descuento se almacenan en PostgreSQL. Las reglas laborales para decidir descuentos deben validarse con la empresa; el portal conserva la determinación manual de Talento Humano y no calcula valores salariales.

## Incapacidades

- El empleado registra fecha inicial y final, con certificado obligatorio en PDF, JPG o PNG (máximo 9 MB). El portal calcula los días calendario incluyendo ambas fechas; no calcula pagos ni descuentos.
- Entidad de salud y observaciones son opcionales. No se debe ingresar diagnóstico ni detalles clínicos en las observaciones.
- TH revisa el certificado y aprueba o rechaza la incapacidad; las aprobadas pasan a la bandeja separada de Nómina.
- Nómina solo ve los datos mínimos para procesar: empleado, área, fechas y días. Tras la aprobación de TH puede abrir una vista previa del certificado, pero no ve la entidad de salud ni las observaciones.
- Los certificados se guardan aparte en `instance/soportes_incapacidades`. El empleado titular y TH pueden consultarlos; Nómina solo puede verlos después de la aprobación de TH. Las respuestas se sirven sin caché.
- Las tablas nuevas se crean automáticamente al iniciar el portal. El empleado abre **Incapacidades**; TH usa **Gestión de incapacidades** y Nómina **Incapacidades para procesar**.

## Certificaciones laborales y desprendibles

- En **Solicitudes laborales**, los empleados pueden solicitar una certificación laboral e indicar su uso, o pedir un desprendible seleccionando mes y año.
- Las certificaciones se enrutan únicamente a Talento Humano; los desprendibles, únicamente a Nómina. Cada área adjunta el documento final en PDF para marcar la solicitud como atendida.
- El empleado consulta el estado y descarga el PDF cuando esté disponible. Solo el empleado titular y el área responsable pueden acceder al documento; se entrega como descarga privada sin caché.
- Los documentos se guardan fuera del directorio público, en `instance/documentos_solicitudes`, con nombres aleatorios. Se aceptan PDF válidos de máximo 9 MB.
- Las nuevas solicitudes y sus tablas se crean automáticamente al iniciar el portal. TH encuentra **Certificaciones laborales** en su inicio y Nómina encuentra **Desprendibles de nómina**.

## Reportes

- Admin y TH pueden consultar permisos e incapacidades por rango de fechas, tipo y estado, y exportar el resultado como CSV.
- Las incapacidades se filtran por fechas que se crucen con el rango seleccionado; los permisos, por su fecha solicitada.
- El reporte no incluye certificados, observaciones ni datos clínicos. Nómina y empleados no tienen acceso al reporte.

## Pruebas

```powershell
.\.venv\Scripts\python.exe -m unittest discover -s tests -v
```
