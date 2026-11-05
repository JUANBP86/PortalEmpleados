$python = Join-Path $PSScriptRoot ".venv\Scripts\python.exe"
if (-not (Test-Path -LiteralPath $python)) {
    Write-Error "No existe el entorno virtual. Siga primero la instalación del README.md."
    exit 1
}

& $python (Join-Path $PSScriptRoot "app.py")
exit $LASTEXITCODE
