@echo off
setlocal
pushd "%~dp0"

if not exist ".venv\Scripts\python.exe" (
    echo No se encontro el entorno virtual del portal.
    echo Ejecute primero: py -m venv .venv
    echo Luego instale dependencias con:
    echo .venv\Scripts\python.exe -m pip install -r requirements.txt
    popd
    pause
    exit /b 1
)

if not exist ".env" (
    echo No se encontro el archivo .env.
    echo Copie .env.example como .env y configure PORTAL_SECRET_KEY.
    popd
    pause
    exit /b 1
)

set "PORT=8510"
for /f "usebackq delims=" %%P in (`.venv\Scripts\python.exe -c "from dotenv import load_dotenv; import os; load_dotenv(); print(os.environ.get('PORTAL_PORT', '8510'))"`) do set "PORT=%%P"

powershell.exe -NoProfile -Command "$ready = $false; try { $r = Invoke-WebRequest -UseBasicParsing -Uri 'http://127.0.0.1:%PORT%/health' -TimeoutSec 2; $ready = $r.StatusCode -eq 200 -and $r.Content.Contains('status') -and $r.Content.Contains('ok') } catch {}; if ($ready) { exit 0 }; try { $r = Invoke-WebRequest -UseBasicParsing -Uri 'http://127.0.0.1:%PORT%/login' -TimeoutSec 2; if ($r.StatusCode -eq 200 -and $r.Content.Contains('Talento Humano')) { exit 2 } } catch {}; exit 1" >nul 2>nul
set "PORTAL_STATUS=%ERRORLEVEL%"

if "%PORTAL_STATUS%"=="0" (
    echo El portal ya esta ejecutandose en el puerto %PORT%.
    start "" "http://localhost:%PORT%/"
    popd
    pause
    exit /b 0
)

if "%PORTAL_STATUS%"=="2" (
    echo El portal ya esta abierto, pero necesita reiniciarse para cargar los cambios.
    echo Cierre la ventana donde se esta ejecutando con Ctrl+C y vuelva a abrir este archivo.
    start "" "http://localhost:%PORT%/"
    popd
    pause
    exit /b 1
)

".venv\Scripts\python.exe" app.py
set "PORTAL_EXIT_CODE=%ERRORLEVEL%"

if not "%PORTAL_EXIT_CODE%"=="0" (
    echo.
    echo El portal se cerro con un error. Revise el mensaje anterior.
)

popd
pause
exit /b %PORTAL_EXIT_CODE%
