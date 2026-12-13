"""
API und Oberfläche als ZWEI getrennte Server (so wie in Docker), verbunden über echtes HTTP.
Außerdem: der Login im gemeinsamen Betrieb (start.bat) und die Zugangsdatei.
"""

import http.cookiejar
import threading
import urllib.error
import urllib.request

import pytest
from werkzeug.serving import make_server

from wg_kasse.anmeldung import Zugang, aus_datei
from wg_kasse.api import create_api
from wg_kasse.app import create_app
from wg_kasse.ui import create_ui
from wg_kasse.ui.client import ApiClient, ApiFehler
from wg_kasse.ui.client import http as http_transport

UI_ZUGANG, API_ZUGANG = Zugang("kasse", "pw-oberflaeche"), Zugang("api", "pw-api")


def starten(app):
    server = make_server("127.0.0.1", 0, app, threaded=True)
    threading.Thread(target=server.serve_forever, daemon=True).start()
    return server, f"http://127.0.0.1:{server.server_port}"


BROWSER = urllib.request.build_opener(urllib.request.HTTPCookieProcessor(http.cookiejar.CookieJar()))


def holen(url, zugang=None, daten=None):
    """Wie ein Browser: folgt Weiterleitungen und behält Cookies (für die Meldungen nach dem Speichern)."""
    anfrage = urllib.request.Request(url, data=daten)
    if zugang:
        anfrage.add_header("Authorization", zugang.kopfzeile())
    try:
        with BROWSER.open(anfrage) as r:
            return r.status, r.read().decode("utf-8"), r.url
    except urllib.error.HTTPError as f:
        return f.code, f.read().decode("utf-8"), url


@pytest.fixture
def getrennt(tmp_path):
    api_server, api_url = starten(create_api(tmp_path / "kasse.db", API_ZUGANG))
    ui_server, ui_url = starten(create_ui(ApiClient(http_transport(api_url, API_ZUGANG)), UI_ZUGANG))
    yield ui_url, api_url
    ui_server.shutdown()
    api_server.shutdown()


def test_getrennt_ueber_http(getrennt):
    ui_url, api_url = getrennt
    assert holen(ui_url + "/")[0] == 401                                   # Browser ohne Login
    status, seite, ziel = holen(ui_url + "/", UI_ZUGANG)
    assert status == 200 and ziel.endswith("/personen")                    # noch nicht eingerichtet -> Startwerte
    daten = b"aktion=start&startmonat=2027-01&spendentopf=12%2C50"
    status, seite, _ = holen(ui_url + "/personen", UI_ZUGANG, daten)
    assert status == 200 and "Startwerte gespeichert" in seite
    # die Daten liegen bei der API
    assert '"startmonat": "2027-01"' in holen(api_url + "/api/v1/status", API_ZUGANG)[1]
    # die Oberfläche hat keine eigene API: /api/… gibt es nur beim API-Server
    assert holen(ui_url + "/api/v1/status", UI_ZUGANG)[0] == 404


def test_oberflaeche_mit_falschem_api_passwort(tmp_path):
    api_server, api_url = starten(create_api(tmp_path / "kasse.db", API_ZUGANG))
    try:
        client = ApiClient(http_transport(api_url, Zugang("api", "falsch")))
        with pytest.raises(ApiFehler) as f:
            client.get("status", dict)
        assert f.value.status == 401
    finally:
        api_server.shutdown()


def test_gemeinsamer_betrieb_mit_login(tmp_path):
    """start.bat: Oberfläche und API in einem Programm – trotzdem jede mit eigenem Login."""
    c = create_app(tmp_path / "kasse.db", UI_ZUGANG, API_ZUGANG).test_client()
    ui, api = {"Authorization": UI_ZUGANG.kopfzeile()}, {"Authorization": API_ZUGANG.kopfzeile()}
    assert c.get("/").status_code == 401
    assert c.get("/", headers=ui).status_code == 302                       # -> Personen (Startwerte)
    assert c.get("/personen", headers=ui).status_code == 200               # Oberfläche kommt an die API
    assert c.get("/api/v1/status").status_code == 401
    assert c.get("/api/v1/status", headers=ui).status_code == 401          # Browser-Login gilt nicht für die API
    assert c.get("/api/v1/status", headers=api).status_code == 200
    assert c.get("/api/docs", headers=api).status_code == 200


def test_zugangsdatei_wird_einmal_angelegt(tmp_path):
    pfad = tmp_path / "zugang.ini"
    ui, api, neu = aus_datei(pfad)
    assert neu and ui.benutzer == "kasse" and api.benutzer == "api"
    assert len(ui.passwort) >= 12 and ui.passwort != api.passwort
    assert aus_datei(pfad) == (ui, api, False)                             # beim nächsten Start dieselben


def test_docker_start_ohne_passwort_bricht_ab(monkeypatch):
    from wg_kasse import start
    monkeypatch.delenv("COSPEND_API_BENUTZER", raising=False)
    monkeypatch.delenv("COSPEND_API_PASSWORT", raising=False)
    with pytest.raises(SystemExit, match="Login"):
        start.zugang_oder_ende("COSPEND_API")
