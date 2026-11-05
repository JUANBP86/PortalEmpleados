# Portal interno de Talento Humano

Portal independiente para centralizar accesos a los módulos de Talento Humano. El módulo existente `capa` no se modifica; el portal lo abre mediante un enlace configurable.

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

El portal escucha por defecto en el puerto `8510`. Para cambiarlo, edite `PORTAL_PORT` en `.env`.
También puede iniciarlo con doble clic en `iniciar.bat`; si ya está activo, abrirá el portal en el navegador en vez de iniciar una segunda instancia.

## Primer acceso

Cree la cuenta administradora; este comando también crea la base de datos:

```powershell
.\.venv\Scripts\python.exe .\app.py crear-admin
```

La contraseña administrativa se define durante la creación y debe tener al menos 12 caracteres. Inicie el portal con `.\iniciar.ps1` e ingrese al panel de administración para crear las cuentas de los empleados.

Las cuentas nuevas creadas desde administración usan la cédula como usuario y los últimos cuatro dígitos como contraseña temporal. En el primer ingreso, el portal exige reemplazarla por una contraseña privada de al menos 12 caracteres. Las cuentas existentes pueden cambiarla desde el enlace **Contraseña** del portal. La cédula debe contener solo dígitos. El portal almacena contraseñas con hash, no en texto plano, y limita los intentos fallidos por cédula y dirección de red.

**Advertencia de seguridad:** los últimos cuatro dígitos de la cédula son fáciles de adivinar y solo se usan para el primer ingreso. El control de intentos reduce intentos automatizados, pero no reemplaza MFA o inicio de sesión corporativo. No exponga el portal a Internet con esta política. Para uso en red empresarial, configure HTTPS y establezca `PORTAL_COOKIE_SECURE=true`.

## Módulos conectados

- **Control de salidas:** `SALIDAS_URL` (por defecto `http://localhost:8501/salidas`).
- **Capacitación:** `CAPACITACION_URL` (por defecto `http://localhost:8502`).

Si un enlace no está configurado con una URL HTTP o HTTPS, el portal lo mostrará como pendiente de configuración. Configure las direcciones del servidor interno en `.env` antes de distribuir el acceso.

Los usuarios y registros de autenticación viven en `instance/portal_th.db`, separado de las bases de datos de los módulos existentes. Los soportes médicos están en `instance/soportes_permisos`; proteja y respalde ambos recursos como información personal sensible.

El inicio de sesión protege el portal, pero los módulos enlazados mantienen su propio acceso. Este portal no crea inicio de sesión único ni impide que alguien abra directamente una URL de módulo; cada sistema debe proteger sus propias rutas si requiere acceso restringido.

## Solicitudes de permisos

- Los empleados crean solicitudes con fecha, horas y motivo; la duración se calcula a partir del horario.
- Si el motivo es una cita médica, se exige constancia o certificado en PDF, JPG o PNG (máximo 9 MB). Los soportes se guardan en `instance/soportes_permisos` con nombre aleatorio y solo el empleado solicitante y Talento Humano pueden descargarlos.
- Una cuenta con rol **TH** aprueba o rechaza cada solicitud. Al aprobar, debe indicar manualmente si es descontable; el sistema no calcula descuentos y envía la solicitud a Nómina.
- Las cuentas de Nómina solo ven las solicitudes enviadas para procesamiento y marcan cuando el trámite quedó registrado. No pueden acceder a los soportes médicos.
- Las bandejas de TH y Nómina permiten filtrar por nombre o cédula, rango de fechas y estado; Nómina puede consultar también los registros ya procesados.
- Desde la administración, al crear una cuenta se solicitan nombre completo, cédula, área o proceso y tipo de cuenta: **Admin**, **Empleado**, **Nómina** o **Talento Humano (TH)**. Admin gestiona usuarios; TH revisa permisos; Nómina procesa los aprobados; Empleado solicita permisos. La contraseña inicial son los últimos cuatro dígitos de la cédula. Los campos y roles se agregan automáticamente a la base existente; se conservan los usuarios y solicitudes.
- Las cuentas desactivadas pueden reactivarse desde la tabla de usuarios.

El estado y la decisión de descuento se almacenan en `instance/portal_th.db`. Las reglas laborales para decidir descuentos deben validarse con la empresa; el portal conserva la determinación manual de Talento Humano y no calcula valores salariales.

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
