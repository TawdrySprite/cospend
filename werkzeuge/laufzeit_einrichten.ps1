# laufzeit_einrichten.ps1 – holt die Laufzeit, die start.bat braucht (einmal nach dem Herunterladen von GitHub).
#
#   python\        Python 3.14 "embeddable" von python.org (ohne Installation, nur dieser Ordner)
#   bibliotheken\  die Bibliotheken aus requirements.txt (Flask, openpyxl, fpdf2 …)
#
# Beide Ordner stehen nicht in git (siehe .gitignore), weil sie sich aus requirements.txt jederzeit
# neu erzeugen lassen. Aufruf im Projektordner (PowerShell):
#
#   powershell -ExecutionPolicy Bypass -File werkzeuge\laufzeit_einrichten.ps1
#
# Voraussetzung nur für diesen einen Schritt: ein installiertes Python 3.14 mit pip (Befehl "py").
# Danach läuft CoSpend mit start.bat ganz ohne installiertes Python.

$ErrorActionPreference = "Stop"
$PythonVersion = "3.14.10"
$Projekt = Split-Path -Parent $PSScriptRoot
$PythonOrdner = Join-Path $Projekt "python"
$Bibliotheken = Join-Path $Projekt "bibliotheken"

# 1. Python (embeddable) herunterladen und auspacken
if (-not (Test-Path (Join-Path $PythonOrdner "python.exe"))) {
    $zip = Join-Path $env:TEMP "python-$PythonVersion-embed-amd64.zip"
    Write-Host "Lade Python $PythonVersion ..."
    Invoke-WebRequest "https://www.python.org/ftp/python/$PythonVersion/python-$PythonVersion-embed-amd64.zip" -OutFile $zip
    Expand-Archive $zip -DestinationPath $PythonOrdner -Force
    Remove-Item $zip
}

# 2. Python sagen, wo CoSpend (Projektordner "..") und die Bibliotheken liegen (Datei python314._pth)
$pth = Get-ChildItem $PythonOrdner -Filter "python*._pth" | Select-Object -First 1
Set-Content $pth.FullName -Encoding ascii -Value @("python314.zip", ".", "..", "..\bibliotheken")

# 3. Bibliotheken in genau den Versionen aus requirements.txt
Write-Host "Installiere die Bibliotheken nach $Bibliotheken ..."
py -3.14 -m pip install --upgrade --target $Bibliotheken -r (Join-Path $Projekt "requirements.txt")
if ($LASTEXITCODE -ne 0) { throw "pip ist fehlgeschlagen." }

Write-Host "Fertig. CoSpend startet jetzt mit start.bat."
