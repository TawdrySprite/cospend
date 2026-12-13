"""
ui – Die Bedienoberfläche im Browser (eine eigene Schicht).

    HIER: Oberfläche  ->  REST-API (api/)  ->  Logik (dienste/)  ->  Datenzugriff (datenbank/)

Die Oberfläche liest Formulare, schickt sie an die API und zeigt die Antworten (DTOs aus vertrag/)
mit den HTML-Vorlagen in wg_kasse/templates an. Sie rechnet nichts, prüft nichts und kennt die
Datenbank nicht – sie spricht AUSSCHLIESSLICH über den ApiClient (ui/client.py) mit der API.
Ein Test (tests/test_architektur.py) passt auf, dass das so bleibt.

Aufbau:
  seiten/    je Menüpunkt eine Datei mit den Seiten (Flask-Routen)
  menue.py   das Menü      hilfen.py  kleine gemeinsame Hilfen      filter.py  Anzeige-Filter für die Vorlagen
  client.py  der Weg zur API                                         masken.py  Spalten der Eingabetabellen
"""

import secrets

from flask import Flask, render_template

from wg_kasse.anzeige import HINWEIS_DETAILS
from wg_kasse.ui.client import ApiClient, ApiFehler
from wg_kasse.ui.filter import filter_einrichten
from wg_kasse.ui.menue import menue_einrichten
from wg_kasse.ui.seiten import anteile, auto, berichte, eintragen, kontobuch, personen, uebersicht
from wg_kasse.vertrag import DIREKT_VOM_KONTO


def create_ui(api: ApiClient, geheimnis: str | None = None) -> Flask:
    """Die Oberfläche. api: der Weg zur API; geheimnis: Schlüssel für die Meldungen (sonst zufällig)."""
    app = Flask(__name__, template_folder="../templates", static_folder="../static")
    app.secret_key = geheimnis or secrets.token_hex(16)
    app.config["API_CLIENT"] = api
    app.jinja_env.globals["DIREKT_VOM_KONTO"] = DIREKT_VOM_KONTO
    app.jinja_env.globals["HINWEIS_DETAILS"] = HINWEIS_DETAILS
    filter_einrichten(app)
    menue_einrichten(app)

    @app.errorhandler(ApiFehler)
    def api_fehler(f):
        """Sicherheitsnetz: Lehnt die API etwas ab, das die Seite nicht selbst abfängt, erscheint statt
        "Internal Server Error" eine verständliche Seite mit dem Grund."""
        return render_template("fehler.html", text=str(f)), 404 if f.status == 404 else 409

    # Reihenfolge wie im Menü
    for seiten in (uebersicht, eintragen, auto, personen, anteile, kontobuch, berichte):
        seiten.routen(app)
    return app
