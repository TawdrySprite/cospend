"""
API und Oberfläche als ZWEI getrennte Server (so wie in Docker), verbunden über echtes HTTP –
und zum Vergleich der gemeinsame Betrieb in einem Programm (start.bat).
"""

import http.cookiejar
import threading
import urllib.error
import urllib.request

import pytest
from werkzeug.serving import make_server

from wg_kasse.api import create_api
from wg_kasse.app import create_app
from wg_kasse.ui import create_ui
from wg_kasse.ui.client import ApiClient
from wg_kasse.ui.client import http as http_transport


def starten(app):
    server = make_server("127.0.0.1", 0, app, threaded=True)
    threading.Thread(target=server.serve_forever, daemon=True).start()
    return server, f"http://127.0.0.1:{server.server_port}"


BROWSER = urllib.request.build_opener(urllib.request.HTTPCookieProcessor(http.cookiejar.CookieJar()))


def holen(url, daten=None):
    """Wie ein Browser: folgt Weiterleitungen und behält Cookies (für die Meldungen nach dem Speichern)."""
    try:
        with BROWSER.open(urllib.request.Request(url, data=daten)) as r:
            return r.status, r.read().decode("utf-8"), r.url
    except urllib.error.HTTPError as f:
        return f.code, f.read().decode("utf-8"), url


@pytest.fixture
def getrennt(tmp_path):
    api_server, api_url = starten(create_api(tmp_path / "kasse.db"))
    ui_server, ui_url = starten(create_ui(ApiClient(http_transport(api_url))))
    yield ui_url, api_url
    ui_server.shutdown()
    api_server.shutdown()


def test_getrennt_ueber_http(getrennt):
    ui_url, api_url = getrennt
    status, seite, ziel = holen(ui_url + "/")
    assert status == 200 and ziel.endswith("/personen")                    # noch nicht eingerichtet -> Startwerte
    daten = b"aktion=start&startmonat=2027-01&spendentopf=12%2C50"
    status, seite, _ = holen(ui_url + "/personen", daten)
    assert status == 200 and "Startwerte gespeichert" in seite
    # die Daten liegen bei der API
    assert '"startmonat": "2027-01"' in holen(api_url + "/api/v1/status")[1]
    # die Oberfläche hat keine eigene API: /api/… gibt es nur beim API-Server
    assert holen(ui_url + "/api/v1/status")[0] == 404


def test_gemeinsamer_betrieb(tmp_path):
    """start.bat: Oberfläche und API in einem Programm – /api/… geht an die API, alles andere an die Seiten."""
    c = create_app(tmp_path / "kasse.db").test_client()
    assert c.get("/").status_code == 302                                   # -> Personen (Startwerte)
    assert c.get("/personen").status_code == 200                           # Oberfläche kommt an die API
    assert c.get("/api/v1/status").status_code == 200
    assert c.get("/api/docs").status_code == 200
