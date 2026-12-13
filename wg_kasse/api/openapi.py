"""
openapi.py – Die Beschreibung der API für Swagger (OpenAPI 3.0), erzeugt aus endpunkte.py und vertrag.py.

/api/openapi.json   die Beschreibung als JSON (für Programme)
/api/docs           Swagger UI: alle Endpunkte im Browser ansehen und ausprobieren ("Try it out").
                    Läuft offline: die Dateien kommen aus dem Python-Paket swagger-ui-bundle.
"""

import re

from flask import Response, abort, send_from_directory

from wg_kasse.vertrag import FehlerDTO, json_schema

FEHLER_ANTWORTEN = {
    "400": "Anfrage passt nicht zum Vertrag",
    "401": "Nicht angemeldet (Basic Auth)",
    "404": "Gibt es nicht",
    "409": "Eine Regel verbietet es (Text in 'fehler')",
    "422": "Eingaben falsch ('zeilen' = Zeile der Tabelle, 'felder' = Felder)",
}


def _pfad_openapi(flask_pfad: str) -> tuple[str, list[dict]]:
    """'/personen/<name>/auszug' -> '/personen/{name}/auszug' und die Pfad-Parameter."""
    parameter = []

    def ersetzen(m):
        typ, name = m[1] or "", m[2]
        parameter.append({"name": name, "in": "path", "required": True,
                          "schema": {"type": "integer"} if typ == "int" else {"type": "string"}})
        return "{" + name + "}"
    return re.sub(r"<(?:(\w+):)?(\w+)>", ersetzen, flask_pfad), parameter


def openapi_spec(version: str) -> dict:
    from wg_kasse.api import PRAEFIX
    from wg_kasse.api.endpunkte import ENDPUNKTE

    schemas: dict = {}
    fehler_ref = json_schema(FehlerDTO, schemas)
    pfade: dict = {}
    gruppen = []
    for e in ENDPUNKTE:
        pfad, parameter = _pfad_openapi(e.pfad)
        parameter += [{"name": p.name, "in": "query", "required": p.pflicht, "description": p.beschreibung,
                       "schema": {"type": "string"}} for p in e.abfrage]
        if e.antwort is bytes:
            erfolg = {"description": "Datei (Excel, PDF oder PNG)",
                      "content": {"application/octet-stream": {"schema": {"type": "string", "format": "binary"}}}}
        else:
            erfolg = {"description": "OK", "content": {"application/json": {"schema": json_schema(e.antwort, schemas)}}}
        operation = {
            "tags": [e.gruppe], "summary": e.titel, "operationId": e.name, "parameters": parameter,
            "responses": {("201" if e.methode == "POST" else "200"): erfolg,
                          **{code: {"description": text, "content": {"application/json": {"schema": fehler_ref}}}
                             for code, text in FEHLER_ANTWORTEN.items()}},
        }
        if e.koerper is not None:
            operation["requestBody"] = {"required": True,
                                        "content": {"application/json": {"schema": json_schema(e.koerper, schemas)}}}
        pfade.setdefault(PRAEFIX + pfad, {})[e.methode.lower()] = operation
        if e.gruppe not in gruppen:
            gruppen.append(e.gruppe)
    return {
        "openapi": "3.0.3",
        "info": {"title": "CoSpend API", "version": version,
                 "description": "REST-Schnittstelle der WG-Kasse CoSpend. Beträge sind exakte Brüche als Text "
                                "(\"1234/100\" = 12,34 €); Eingaben werden als Text geschickt, wie man sie "
                                "eintippt (\"12,50\"). Anmeldung: Basic Auth (Zugang [api] in daten/zugang.ini)."},
        "servers": [{"url": "/"}],
        "tags": [{"name": g} for g in gruppen],
        "paths": pfade,
        "components": {"schemas": schemas, "securitySchemes": {"basic": {"type": "http", "scheme": "basic"}}},
        "security": [{"basic": []}],
    }


SWAGGER_SEITE = """<!doctype html>
<html lang="de"><head><meta charset="utf-8"><title>CoSpend API – Swagger</title>
<link rel="stylesheet" href="/api/docs/swagger-ui.css"></head>
<body><div id="swagger-ui"></div>
<script src="/api/docs/swagger-ui-bundle.js"></script>
<script>SwaggerUIBundle({url: "/api/openapi.json", dom_id: "#swagger-ui", deepLinking: true});</script>
</body></html>"""


def swagger_route(api):
    try:
        from swagger_ui_bundle import swagger_ui_path
    except ImportError:                                   # ohne das Paket: nur die JSON-Beschreibung
        swagger_ui_path = None

    @api.get("/api/docs")
    @api.get("/api/docs/")
    def swagger():
        if swagger_ui_path is None:
            return Response("Swagger UI ist nicht installiert (pip install swagger-ui-bundle). "
                            "Die Beschreibung gibt es unter /api/openapi.json.", mimetype="text/plain")
        return Response(SWAGGER_SEITE, mimetype="text/html")

    @api.get("/api/docs/<path:datei>")
    def swagger_datei(datei):
        if swagger_ui_path is None or datei not in ("swagger-ui.css", "swagger-ui-bundle.js"):
            abort(404)
        return send_from_directory(swagger_ui_path, datei)
