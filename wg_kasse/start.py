"""
start.py – API und Oberfläche GETRENNT starten (für Docker, siehe docker-compose.yml).

    python -m wg_kasse.start api           nur die REST-API (Port 8000), Datenbank: COSPEND_DB
    python -m wg_kasse.start oberflaeche   nur die Oberfläche (Port 5000), API unter COSPEND_API_URL

Einstellungen über Umgebungsvariablen:
    COSPEND_DB                   Pfad der Datenbank (Vorgabe /daten/wg_kasse.db)
    COSPEND_API_URL              wo die Oberfläche die API findet (Vorgabe http://api:8000)
    COSPEND_HOST, COSPEND_PORT   worauf der Server hört
    COSPEND_BENUTZER/_PASSWORT          Anmeldung im Browser          } Pflicht: ohne Zugang
    COSPEND_API_BENUTZER/_API_PASSWORT  Anmeldung Oberfläche -> API   } startet nichts
    COSPEND_GEHEIMNIS            Schlüssel für Meldungen in der Oberfläche (optional)

Für den normalen Start auf dem eigenen Rechner gibt es start.bat (beides in einem Programm, app.py).
"""

import os
import sys

from wg_kasse.anmeldung import aus_umgebung


def zugang_oder_ende(praefix: str):
    zugang = aus_umgebung(praefix)
    if zugang is None:
        sys.exit(f"Abbruch: {praefix}_BENUTZER und {praefix}_PASSWORT müssen gesetzt sein "
                 f"(CoSpend startet nie ohne Login).")
    return zugang


def main(argumente: list[str]) -> None:
    from waitress import serve
    teil = argumente[0] if argumente else ""
    host = os.environ.get("COSPEND_HOST", "0.0.0.0")
    if teil == "api":
        from wg_kasse.api import VERSION, create_api
        api = create_api(os.environ.get("COSPEND_DB", "/daten/wg_kasse.db"), zugang_oder_ende("COSPEND_API"))
        port = int(os.environ.get("COSPEND_PORT", "8000"))
        print(f"CoSpend-API {VERSION} auf {host}:{port} – Swagger unter /api/docs", flush=True)
        serve(api, host=host, port=port, threads=8)
    elif teil == "oberflaeche":
        from wg_kasse.ui import create_ui
        from wg_kasse.ui.client import ApiClient, http
        url = os.environ.get("COSPEND_API_URL", "http://api:8000")
        ui = create_ui(ApiClient(http(url, zugang_oder_ende("COSPEND_API"))), zugang_oder_ende("COSPEND"),
                       geheimnis=os.environ.get("COSPEND_GEHEIMNIS"))
        port = int(os.environ.get("COSPEND_PORT", "5000"))
        print(f"CoSpend-Oberfläche auf {host}:{port} – API: {url}", flush=True)
        serve(ui, host=host, port=port, threads=8)
    else:
        sys.exit("Aufruf: python -m wg_kasse.start api | oberflaeche")


if __name__ == "__main__":
    main(sys.argv[1:])
