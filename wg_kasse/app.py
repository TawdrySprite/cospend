"""
app.py – Startpunkt von CoSpend: setzt die Schichten zusammen und startet den Server.

Start: Doppelklick auf start.bat  (oder im Terminal: python -m wg_kasse.app)
Die Seite läuft nur auf diesem Rechner unter http://127.0.0.1:5000 – von außen nicht erreichbar.
Einen Login gibt es zurzeit nicht (geplant: ein Zugang zum Bearbeiten und einer nur zum Ansehen).

Aufbau (jede Schicht spricht nur mit der darunter, siehe docs/ARCHITEKTUR.md):

    Browser
      │
    Oberfläche      wg_kasse/ui/        Seiten, Formulare, Menü – rechnet nichts
      │  REST/JSON mit DTOs (vertrag/)
    REST-API        wg_kasse/api/       /api/v1/…, Swagger unter /api/docs
      │
    Logik           wg_kasse/dienste/   Anwendungsfälle: prüfen, rechnen (mit logik/auto/bericht.py)
      │
    Datenzugriff    wg_kasse/datenbank/ + migrationen.py   SQLite-Datei daten/wg_kasse.db

Hier mit start.bat laufen Oberfläche und API in EINEM Programm: Adressen /api/… gehen an die API,
alles andere an die Oberfläche; die Oberfläche ruft die API direkt im Prozess auf. In Docker laufen
beide getrennt (siehe start.py, docker-compose.yml).
"""

import os
import threading
import webbrowser
from pathlib import Path

from flask import Flask

from wg_kasse.api import create_api
from wg_kasse.ui import create_ui
from wg_kasse.ui.client import ApiClient, in_prozess

PROJEKT = Path(__file__).resolve().parent.parent
STANDARD_DB = PROJEKT / "daten" / "wg_kasse.db"


class Weiche:
    """WSGI-Weiche: Adressen, die mit /api/ beginnen, gehen an die API, alles andere an die Oberfläche."""
    def __init__(self, oberflaeche, api):
        self.oberflaeche, self.api = oberflaeche, api

    def __call__(self, umgebung, start_response):
        ziel = self.api if umgebung.get("PATH_INFO", "").startswith("/api/") else self.oberflaeche
        return ziel(umgebung, start_response)


def create_app(db_pfad: Path | str = STANDARD_DB) -> Flask:
    """Oberfläche + API in einem Programm.
    app.api ist die API-Anwendung (dort steht auch der Pfad der Datenbank: app.api.config["DB_PFAD"])."""
    api = create_api(db_pfad)
    app = create_ui(ApiClient(in_prozess(api)))
    app.api = api
    app.wsgi_app = Weiche(app.wsgi_app, api.wsgi_app)
    return app


def main():
    from waitress import serve
    db_pfad = Path(os.environ.get("COSPEND_DB", STANDARD_DB))
    app = create_app(db_pfad)
    print("CoSpend läuft unter http://127.0.0.1:5000  –  Beenden: dieses Fenster schließen.")
    print("  API und Swagger:  http://127.0.0.1:5000/api/docs")
    threading.Timer(1.0, lambda: webbrowser.open("http://127.0.0.1:5000")).start()
    serve(app, host="127.0.0.1", port=5000, threads=8)


if __name__ == "__main__":
    main()
