"""
Gemeinsame Vorbereitung für die Browser-Tests.

Hier läuft CoSpend wirklich als Webseite (auf einem freien Port, nur auf diesem Rechner),
und ein echter Browser (Chromium, unsichtbar) bedient sie wie ein Mensch: klicken, tippen, Tab drücken.
Jeder Test bekommt eine eigene, leere Test-Datenbank – die echten Daten werden nie angefasst.

Start nur der Browser-Tests:   F:\\Python314\\python.exe -m pytest tests/browser -q
Zum Zuschauen (Browser sichtbar, langsam):   set WGKASSE_ZEIGEN=1  und dann wie oben.
"""

import os
import threading

import pytest

if os.path.isdir(r"F:\playwright-browser"):            # Browser-Ablage auf dem Entwicklungsrechner
    os.environ.setdefault("PLAYWRIGHT_BROWSERS_PATH", r"F:\playwright-browser")
playwright_api = pytest.importorskip("playwright.sync_api")

from werkzeug.serving import make_server  # noqa: E402

from wg_kasse.app import create_app  # noqa: E402


@pytest.fixture(scope="session")
def server(tmp_path_factory):
    """Startet CoSpend einmal für alle Browser-Tests. Die Datenbank wird pro Test umgestellt."""
    app = create_app(tmp_path_factory.mktemp("start") / "kasse.db")
    srv = make_server("127.0.0.1", 0, app, threaded=True)
    threading.Thread(target=srv.serve_forever, daemon=True).start()
    srv.app = app
    srv.url = f"http://127.0.0.1:{srv.server_port}"
    yield srv
    srv.shutdown()


@pytest.fixture(scope="session")
def browser():
    zeigen = os.environ.get("WGKASSE_ZEIGEN") == "1"
    with playwright_api.sync_playwright() as p:
        b = p.chromium.launch(headless=not zeigen, slow_mo=300 if zeigen else 0)
        yield b
        b.close()


@pytest.fixture
def kasse(server, browser, tmp_path, request):
    """Eine Browser-Seite auf einer frischen, leeren Test-Datenbank.
    kasse.url       – Adresse der Kasse
    kasse.db_pfad   – Pfad der Test-Datenbank (für Kontrollen direkt in der Datenbank)
    kasse.dialoge   – Liste aller Rückfragen (confirm/prompt), die der Browser gezeigt hat
    kasse.antworten – Antworten für prompt()-Rückfragen (z. B. Grund), der Reihe nach"""
    server.app.api.config["DB_PFAD"] = str(tmp_path / "kasse.db")     # die API hält die Datenbank
    kontext = browser.new_context(locale="de-DE", viewport={"width": 1400, "height": 900},
                                  accept_downloads=True)
    seite = kontext.new_page()
    seite.set_default_timeout(5000)
    seite.url_basis = server.url
    seite.db_pfad = server.app.api.config["DB_PFAD"]
    seite.dialoge, seite.antworten = [], []
    seite.ablehnen = 0                     # so viele der nächsten Rückfragen mit "Abbrechen" beantworten
    seite.js_fehler = []
    seite.on("pageerror", lambda fehler: seite.js_fehler.append(str(fehler)))

    def rueckfrage(dialog):
        seite.dialoge.append((dialog.type, dialog.message))
        if seite.ablehnen:
            seite.ablehnen -= 1
            dialog.dismiss()
        elif dialog.type == "prompt":
            dialog.accept(seite.antworten.pop(0) if seite.antworten else "")
        else:
            dialog.accept()
    seite.on("dialog", rueckfrage)
    yield seite
    fehler = list(seite.js_fehler)
    kontext.close()
    if request.node.get_closest_marker("xfail") is None:      # bei bekannten Befunden steht der Fehler im Test
        assert not fehler, f"JavaScript-Fehler auf der Seite: {fehler}"
