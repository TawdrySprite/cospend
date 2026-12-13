@echo off
rem Startet CoSpend und oeffnet es im Browser. Zum Beenden dieses Fenster schliessen.
title CoSpend
cd /d "%~dp0"
if not exist "python\python.exe" (
  echo Die Laufzeit fehlt noch. Einmal ausfuehren:
  echo   powershell -ExecutionPolicy Bypass -File werkzeuge\laufzeit_einrichten.ps1
  pause
  exit /b 1
)
"python\python.exe" -B -m wg_kasse.app
pause
