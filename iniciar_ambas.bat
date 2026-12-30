@echo off
setlocal EnableExtensions EnableDelayedExpansion
pushd "%~dp0"

if /I "%~1"=="interno" goto start_internal
if /I "%~1"=="empleados" goto start_employees

if not exist ".venv\Scripts\python.exe" (
    echo Creando entorno virtual e instalando dependencias...
    py -3 -m venv ".venv"
    if errorlevel 1 (
        echo No se pudo crear el entorno virtual. Instale Python 3.10 o superior.
        popd
        pause
        exit /b 1
    )
    ".venv\Scripts\python.exe" -m pip install --upgrade pip
    ".venv\Scripts\python.exe" -m pip install -r "requirements.txt"
    if errorlevel 1 (
        echo No se pudieron instalar las dependencias.
        popd
        pause
        exit /b 1
    )
)

if not exist ".env" (
    echo Creando configuracion local .env...
    set "PORTAL_SECRET_KEY="
    for /f "delims=" %%S in ('.venv\Scripts\python.exe -c "import secrets; print(secrets.token_hex(32))"') do set "PORTAL_SECRET_KEY=%%S"
    if not defined PORTAL_SECRET_KEY (
        echo No se pudo generar PORTAL_SECRET_KEY.
        popd
        pause
        exit /b 1
    )
    (
        echo PORTAL_SECRET_KEY=!PORTAL_SECRET_KEY!
        echo PORTAL_DB_PATH=instance/portal_th.db
        echo PORTAL_PORT=8510
        echo PORTAL_HOST=0.0.0.0
        echo PORTAL_COOKIE_SECURE=false
        echo PORTAL_EMPLOYEE_ONLY=false
        echo SALIDAS_URL=http://localhost:8501/salidas
        echo CAPACITACION_URL=http://localhost:8502
    ) > ".env"
)

if not exist "instance" mkdir "instance"

start "Portal interno - 8510" /D "%~dp0" cmd /k ""%~f0" interno"
start "Portal empleados - 8511" /D "%~dp0" cmd /k ""%~f0" empleados"
echo Se abrieron las ventanas del portal interno y del portal de empleados.
echo El portal publico solo acepta conexiones locales para el proxy inverso.
popd
exit /b 0

:start_internal
set "PORTAL_EMPLOYEE_ONLY=false"
set "PORTAL_PORT=8510"
set "PORTAL_HOST=0.0.0.0"
set "PORTAL_COOKIE_SECURE=false"
".venv\Scripts\python.exe" app.py
set "PORTAL_EXIT_CODE=%ERRORLEVEL%"
if not "%PORTAL_EXIT_CODE%"=="0" (
    echo.
    echo El portal interno se cerro con un error.
)
popd
pause
exit /b %PORTAL_EXIT_CODE%

:start_employees
if not exist ".venv\Scripts\python.exe" (
    echo No se encontro el entorno virtual del portal.
    echo Ejecute primero: py -m venv .venv
    echo Luego instale dependencias con:
    echo .venv\Scripts\python.exe -m pip install -r requirements.txt
    pause
    exit /b 1
)

if not exist ".env" (
    echo No se encontro el archivo .env.
    echo Copie .env.example como .env y configure la conexion PostgreSQL.
    pause
    exit /b 1
)

if not exist "instance" mkdir "instance"
set "PORTAL_SECRET_KEY="
if not exist "instance\portal_employee_secret.txt" (
    for /f "delims=" %%S in ('.venv\Scripts\python.exe -c "import secrets; print(secrets.token_hex(32))"') do set "PORTAL_SECRET_KEY=%%S"
    if not defined PORTAL_SECRET_KEY (
        echo No se pudo generar la clave de la instancia de empleados.
        pause
        exit /b 1
    )
    >"instance\portal_employee_secret.txt" echo !PORTAL_SECRET_KEY!
)

set "PORTAL_SECRET_KEY="
for /f "usebackq delims=" %%S in ("instance\portal_employee_secret.txt") do set "PORTAL_SECRET_KEY=%%S"
if not defined PORTAL_SECRET_KEY (
    echo No se pudo leer la clave de la instancia de empleados.
    pause
    exit /b 1
)

set "PORTAL_EMPLOYEE_ONLY=true"
set "PORTAL_PORT=8511"
if not defined PORTAL_HOST set "PORTAL_HOST=127.0.0.1"
echo Iniciando portal solo para empleados en %PORTAL_HOST%:8511.
echo Configure el proxy inverso HTTPS en este mismo servidor para acceder desde Internet.
".venv\Scripts\python.exe" app.py
set "PORTAL_EXIT_CODE=%ERRORLEVEL%"

if not "%PORTAL_EXIT_CODE%"=="0" (
    echo.
    echo El portal de empleados se cerro con un error. Revise el mensaje anterior.
)

popd
pause
exit /b %PORTAL_EXIT_CODE%

