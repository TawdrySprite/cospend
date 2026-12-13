@echo off
rem Startet CoSpend und oeffnet es im Browser. Zum Beenden dieses Fenster schliessen.
title CoSpend
cd /d "%~dp0"
"python\python.exe" -m wg_kasse.app
pause
