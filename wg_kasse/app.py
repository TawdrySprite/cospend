"""
app.py – Startpunkt von CoSpend: setzt die Schichten zusammen und startet den Server.

Start: Doppelklick auf start.bat  (oder im Terminal: python -m wg_kasse.app)
Die Seite läuft nur auf diesem Rechner unter http://127.0.0.1:5000 – von außen nicht erreichbar.

Aufbau seit v2.0 (jede Schicht spricht nur mit der darunter):

    Browser
      │  Basic Login (Zugang [oberflaeche] in daten/zugang.ini)
    Oberfläche      wg_kasse/ui/        Seiten, Formulare, Menü – rechnet nichts
      │  REST/JSON mit DTOs (vertrag.py), Basic Login (Zugang [api])
    REST-API        wg_kasse/api/       /api/v1/…, Swagger unter /api/docs
      │
    Logik           wg_kasse/dienste.py Anwendungsfälle: prüfen, rechnen (mit logik/auto/bericht.py)
      │
    Datenzugriff    wg_kasse/datenbank.py + migrationen.py   SQLite-Datei daten/wg_kasse.db

Hier mit start.bat laufen Oberfläche und API in EINEM Programm: Adressen /api/… gehen an die API,
alles andere an die Oberfläche; die Oberfläche ruft die API direkt im Prozess auf. In Docker laufen
beide getrennt (siehe start.py, docker-compose.yml).
"""

import os
import threading
import webbrowser
from pathlib import Path

from flask import Flask

from wg_kasse.anmeldung import Zugang, aus_datei, aus_umgebung
from wg_kasse.api import VERSION, create_api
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


def create_app(db_pfad: Path | str = STANDARD_DB, zugang: Zugang | None = None,
               api_zugang: Zugang | None = None) -> Flask:
    """Oberfläche + API in einem Programm. Ohne Zugänge (None) gibt es keinen Login – nur für Tests;
    der richtige Start (main) setzt immer beide.
    app.api ist die API-Anwendung (dort steht auch der Pfad der Datenbank: app.api.config["DB_PFAD"])."""
    api = create_api(db_pfad, api_zugang)
    app = create_ui(ApiClient(in_prozess(api, api_zugang)), zugang)
    app.api = api
    app.wsgi_app = Weiche(app.wsgi_app, api.wsgi_app)
    return app


def zugaenge(daten_ordner: Path) -> tuple[Zugang, Zugang, bool]:
    """Zugänge aus den Umgebungsvariablen (Docker) oder sonst aus daten/zugang.ini."""
    ui, api = aus_umgebung("COSPEND"), aus_umgebung("COSPEND_API")
    if ui and api:
        return ui, api, False
    return aus_datei(daten_ordner / "zugang.ini")


def main():
    from waitress import serve
    db_pfad = Path(os.environ.get("COSPEND_DB", STANDARD_DB))
    ui_zugang, api_zugang, neu = zugaenge(db_pfad.parent)
    app = create_app(db_pfad, ui_zugang, api_zugang)
    print(f"CoSpend {VERSION} läuft unter http://127.0.0.1:5000  –  Beenden: dieses Fenster schließen.")
    print(f"  Anmeldung im Browser:  Benutzer {ui_zugang.benutzer}  /  Passwort {ui_zugang.passwort}")
    print(f"  API und Swagger:       http://127.0.0.1:5000/api/docs  (Benutzer {api_zugang.benutzer}, "
          f"Passwort in {db_pfad.parent / 'zugang.ini'})")
    if neu:
        print(f"  (Zugangsdaten neu angelegt in {db_pfad.parent / 'zugang.ini'} – dort lassen sie sich ändern.)")
    threading.Timer(1.0, lambda: webbrowser.open("http://127.0.0.1:5000")).start()
    serve(app, host="127.0.0.1", port=5000, threads=8)


if __name__ == "__main__":
    main()
