"""
api – Die REST-Schnittstelle von CoSpend (seit v2.0).

    Oberfläche (ui/)  ->  HIER: REST-API  ->  Logik (dienste.py)  ->  Datenzugriff (datenbank.py)

Alle Adressen beginnen mit /api/v1. Daten gehen als JSON hin und her, in der Form der DTOs aus
vertrag.py. Die Liste aller Endpunkte steht in endpunkte.py – daraus entstehen sowohl die Flask-Routen
als auch die Beschreibung für Swagger (/api/openapi.json, ansehen unter /api/docs).

Antworten:
    200/201  das DTO als JSON (oder eine Datei bei Excel/PDF/PNG)
    400      die Anfrage passt nicht zum Vertrag (z. B. Feld fehlt)        -> FehlerDTO
    401      nicht angemeldet (Basic Auth)
    404      gibt es nicht
    409      eine Regel verbietet es (z. B. Monat abgeschlossen)          -> FehlerDTO
    422      Eingaben falsch (zeilen = welche Zeile der Tabelle, felder) -> FehlerDTO
"""

import json
from pathlib import Path

from flask import Flask, Response, g, request

from wg_kasse import dienste
from wg_kasse.anmeldung import Zugang
from wg_kasse.api.endpunkte import ENDPUNKTE, Aufruf
from wg_kasse.api.openapi import openapi_spec, swagger_route
from wg_kasse.vertrag import FehlerDTO, aus_json, nach_json

VERSION = "2.2.0"
PRAEFIX = "/api/v1"


def json_antwort(daten, status: int = 200) -> Response:
    return Response(json.dumps(nach_json(daten), ensure_ascii=False), status=status, mimetype="application/json")


def create_api(db_pfad: Path | str, zugang: Zugang | None = None) -> Flask:
    """Die API als eigene Flask-Anwendung. zugang=None: ohne Login (nur für Tests)."""
    api = Flask(__name__)
    Path(db_pfad).parent.mkdir(parents=True, exist_ok=True)
    api.config["DB_PFAD"] = str(db_pfad)

    def db():
        if "db" not in g:
            g.db = dienste.verbindung(api.config["DB_PFAD"])
        return g.db

    @api.teardown_appcontext
    def schliessen(_fehler):
        verbindung = g.pop("db", None)
        if verbindung is not None:
            verbindung.close()

    @api.before_request
    def anmelden():
        if zugang is not None and not zugang.passt(request.authorization):
            return Response(json.dumps({"fehler": "Bitte anmelden (Basic Auth)."}, ensure_ascii=False), 401,
                            {"WWW-Authenticate": 'Basic realm="CoSpend API", charset="UTF-8"'},
                            mimetype="application/json")

    # --- Fehler -> JSON ------------------------------------------------------------
    @api.errorhandler(dienste.FehlerMitFeldern)
    def felder_falsch(f):
        return json_antwort(FehlerDTO(str(f), felder=f.felder, meldungen=f.meldungen), 422)

    @api.errorhandler(dienste.StapelFehler)
    def zeilen_falsch(f):
        return json_antwort(FehlerDTO(str(f), zeilen=f.zeilen), 422)

    @api.errorhandler(dienste.Fehler)
    def regel(f):
        return json_antwort(FehlerDTO(str(f)), 409)

    @api.errorhandler(dienste.NichtGefunden)
    def unbekannt(f):
        return json_antwort(FehlerDTO(str(f)), 404)

    @api.errorhandler(404)
    def keine_adresse(_f):
        return json_antwort(FehlerDTO(f"Unbekannte Adresse {request.path}"), 404)

    @api.errorhandler(405)
    def falsche_methode(_f):
        return json_antwort(FehlerDTO(f"{request.method} ist für {request.path} nicht erlaubt."), 405)

    # --- die Endpunkte aus der Tabelle --------------------------------------------
    def ansicht(e):
        def ausfuehren(**pfad):
            koerper = None
            if e.koerper is not None:
                try:
                    koerper = aus_json(e.koerper, request.get_json(force=True, silent=False))
                except ValueError as f:
                    return json_antwort(FehlerDTO(f"Anfrage passt nicht zum Vertrag: {f}"), 400)
                except Exception:                                     # kein gültiges JSON
                    return json_antwort(FehlerDTO("Anfrage passt nicht zum Vertrag: kein gültiges JSON."), 400)
            ergebnis = e.funktion(Aufruf(db(), api.config["DB_PFAD"], pfad, request.args, koerper, VERSION))
            if e.antwort is bytes:                                    # Datei: (Inhalt, Name, Medientyp)
                inhalt, name, medientyp = ergebnis
                art = "inline" if medientyp.startswith("image/") and "download" not in request.args else "attachment"
                return Response(inhalt, mimetype=medientyp,
                                headers={"Content-Disposition": _dateikopf(art, name)})
            return json_antwort(ergebnis, 201 if e.methode == "POST" else 200)
        ausfuehren.__name__ = e.name
        return ausfuehren

    for e in ENDPUNKTE:
        api.add_url_rule(PRAEFIX + e.pfad, e.name, ansicht(e), methods=[e.methode])

    api.add_url_rule("/api/openapi.json", "openapi", lambda: json_antwort(openapi_spec(VERSION)))
    swagger_route(api)
    return api


def _dateikopf(art: str, name: str) -> str:
    from urllib.parse import quote
    ascii_name = name.encode("ascii", "replace").decode().replace("?", "_")
    return f"{art}; filename=\"{ascii_name}\"; filename*=UTF-8''{quote(name)}"
