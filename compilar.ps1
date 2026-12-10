# Genera dist\ConversorPDFaEPUB.exe (un único archivo, con icono).
# Uso desde la carpeta del proyecto:  powershell -ExecutionPolicy Bypass -File compilar.ps1
$ErrorActionPreference = "Stop"
if (-not (Test-Path .venv)) { python -m venv .venv }
.\.venv\Scripts\python.exe -m pip install -q -r requirements.txt "pyinstaller>=6.16,<7"
.\.venv\Scripts\python.exe -m PyInstaller --noconfirm --clean --onefile --windowed `
    --name ConversorPDFaEPUB --icon icono.ico --add-data "icono.ico;." app.py
Write-Host "Listo: dist\ConversorPDFaEPUB.exe"
