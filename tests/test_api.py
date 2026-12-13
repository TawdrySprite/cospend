"""
Tests für die REST-API (/api/v1): Anmeldung, Vertrag, Fehlercodes, Dateien, Swagger.
Die API wird hier direkt angesprochen – ohne Oberfläche, wie es ein anderes Programm tun würde.
"""

from fractions import Fraction

import pytest

from wg_kasse.anmeldung import Zugang
from wg_kasse.api import create_api
from wg_kasse.api.endpunkte import ENDPUNKTE

ZUGANG = Zugang("api", "geheim")
KOPF = {"Authorization": ZUGANG.kopfzeile()}


@pytest.fixture
def api(tmp_path):
    c = create_api(tmp_path / "kasse.db", ZUGANG).test_client()

    def anfrage(methode, adresse, **kw):
        kw.setdefault("headers", KOPF)
        return c.open(f"/api/v1/{adresse}", method=methode, **kw)
    anfrage.roh = c
    return anfrage


@pytest.fixture
def eingerichtet(api):
    assert api("PUT", "einrichtung/startwerte", json={"startmonat": "2027-01", "spendentopf": "100"}).status_code == 200
    assert api("POST", "personen", json=[{"name": "Anna", "startsaldo": "50"}, {"name": "Ben"}]).status_code == 201
    assert api("POST", "kategorien", json=["Einkauf", "Haus/Garten"]).status_code == 201
    assert api("PUT", "anteile", json={"monat": "2027-01", "werte": {
        "Anna|Einkauf": "100", "Ben|Einkauf": "100", "Anna|Haus/Garten": "100"}}).status_code == 200
    return api


# ----------------------------------------------------------------------------- Anmeldung

def test_ohne_anmeldung_401(api):
    r = api("GET", "status", headers={})
    assert r.status_code == 401
    assert "Basic" in r.headers["WWW-Authenticate"]


def test_falsches_passwort_401(api):
    assert api("GET", "status", headers={"Authorization": Zugang("api", "falsch").kopfzeile()}).status_code == 401
    assert api("GET", "status", headers={"Authorization": Zugang("kasse", "geheim").kopfzeile()}).status_code == 401


def test_auch_swagger_braucht_anmeldung(api):
    assert api.roh.get("/api/docs").status_code == 401
    assert api.roh.get("/api/openapi.json").status_code == 401
    assert api.roh.get("/api/docs", headers=KOPF).status_code == 200


# ----------------------------------------------------------------------------- Vertrag und Fehlercodes

def test_status_vor_und_nach_einrichtung(api):
    assert api("GET", "status").get_json()["eingerichtet"] is False
    api("PUT", "einrichtung/startwerte", json={"startmonat": "2027-01"})
    s = api("GET", "status").get_json()
    assert s["offener_monat"] == "2027-01" and s["monate_mit_naechstem"] == ["2027-01", "2027-02"]


def test_betraege_als_exakte_brueche(eingerichtet):
    r = eingerichtet("POST", "masken/ausgaben", json={"monat": "2027-01", "zeilen": [
        {"wer": "Anna", "kategorie": "Einkauf", "betrag": "10"}]})
    assert r.status_code == 201 and r.get_json()["anzahl"] == 1
    u = eingerichtet("GET", "uebersicht").get_json()
    staende = {p["name"]: Fraction(p["jetzt"]) for p in u["personen"]}
    assert staende == {"Anna": 55, "Ben": -5}
    assert eingerichtet("GET", "masken/ausgaben").get_json()["summe"] == "10"


def test_koerper_passt_nicht_400(eingerichtet):
    r = eingerichtet("PUT", "einrichtung/startwerte", json={"monat": "2027-01"})
    assert r.status_code == 400 and "startmonat: fehlt" in r.get_json()["fehler"]
    r = eingerichtet("PUT", "einrichtung/startwerte", data="kein json", headers={**KOPF, "Content-Type": "application/json"})
    assert r.status_code == 400


def test_regel_verletzt_409(eingerichtet):
    r = eingerichtet("POST", "monate/2026-12/abschluss")
    assert r.status_code == 409 and r.get_json()["fehler"]


def test_falsche_zeilen_422_mit_nummer(eingerichtet):
    """Leere Zeilen zählen mit: die Nummer passt zur Zeile, die geschickt wurde."""
    r = eingerichtet("POST", "masken/ausgaben", json={"monat": "2027-01", "zeilen": [
        {"wer": "Anna", "kategorie": "Einkauf", "betrag": "10"}, {}, {"wer": "Ben", "betrag": "x"}]})
    assert r.status_code == 422
    assert list(r.get_json()["zeilen"]) == ["2"]
    assert eingerichtet("GET", "masken/ausgaben").get_json()["eintraege"] == []          # ganz oder gar nicht


def test_falsche_felder_422(eingerichtet):
    r = eingerichtet("PUT", "anteile", json={"monat": "2027-01", "werte": {"Ben|Einkauf": "120"}})
    assert r.status_code == 422 and r.get_json()["felder"] == ["Ben|Einkauf"]


def test_kategorie_mit_schraegstrich_in_der_adresse(eingerichtet):
    r = eingerichtet("PATCH", "kategorien/Haus%2FGarten", json={"aktiv": False})
    assert r.status_code == 200
    kat = {k["name"]: k["aktiv"] for k in eingerichtet("GET", "einrichtung").get_json()["kategorien"]}
    assert kat["Haus/Garten"] is False


def test_person_mit_schraegstrich_abgelehnt(eingerichtet):
    r = eingerichtet("POST", "personen", json=[{"name": "A/B"}])
    assert r.status_code == 409 and "Schrägstrich" in r.get_json()["fehler"]


def test_unbekannt_404(eingerichtet):
    assert eingerichtet("GET", "gibt-es-nicht").status_code == 404
    assert eingerichtet("GET", "bilder/quatsch", query_string={"monat": "2027-01"}).status_code == 404


def test_falsche_methode_405(eingerichtet):
    assert eingerichtet("DELETE", "status").status_code == 405


# ----------------------------------------------------------------------------- Dateien

def test_dateien(eingerichtet):
    r = eingerichtet("GET", "monate/2027-01/excel", query_string={"details": "1"})
    assert r.status_code == 200 and r.data[:2] == b"PK"                  # xlsx = zip
    assert "CoSpend_Monatsuebersicht_2027-01.xlsx" in r.headers["Content-Disposition"]
    r = eingerichtet("GET", "monate/2027-01/pdf")
    assert r.data[:4] == b"%PDF" and r.headers["Content-Disposition"].startswith("attachment")
    r = eingerichtet("GET", "bilder/kontostaende", query_string={"monat": "2027-01"})
    assert r.mimetype == "image/png" and r.headers["Content-Disposition"].startswith("inline")


# ----------------------------------------------------------------------------- alle Lese-Endpunkte

def test_alle_lese_endpunkte_antworten(eingerichtet):
    """Jeder GET-Endpunkt ohne Pflichtangaben liefert 200 und JSON nach Vertrag."""
    from wg_kasse.vertrag import aus_json
    eingerichtet("POST", "fahrzeuge", json={"name": "Micra", "km_start": "1000"})
    werte = {"monat": "2027-01", "maske": "ausgaben", "name": "Micra", "teil": "fahrten", "art": "anteile"}
    geprueft = 0
    for e in ENDPUNKTE:
        if e.methode != "GET" or any(p.pflicht and p.name != "monat" for p in e.abfrage):
            continue
        adresse = e.pfad
        for k, v in werte.items():
            adresse = adresse.replace(f"<{k}>", v)
        r = eingerichtet("GET", adresse.lstrip("/"), query_string={"monat": "2027-01"} if e.antwort is bytes else {})
        assert r.status_code == 200, (e.name, r.get_data(as_text=True)[:200])
        if e.antwort is not bytes:
            aus_json(e.antwort, r.get_json())                              # passt zum Vertrag
        geprueft += 1
    assert geprueft >= 15


# ----------------------------------------------------------------------------- Swagger

def test_openapi_beschreibt_alle_endpunkte(api):
    spec = api.roh.get("/api/openapi.json", headers=KOPF).get_json()
    assert spec["openapi"].startswith("3.")
    operationen = {(m.upper(), p) for p, ops in spec["paths"].items() for m in ops}
    assert len(operationen) == len(ENDPUNKTE)
    assert ("PATCH", "/api/v1/kategorien/{name}") in operationen
    assert spec["paths"]["/api/v1/masken/{maske}"]["post"]["requestBody"]["content"]["application/json"]["schema"] == \
        {"$ref": "#/components/schemas/TabellenEingabeDTO"}
    assert spec["components"]["securitySchemes"]["basic"]["scheme"] == "basic"


def test_swagger_offline(api):
    seite = api.roh.get("/api/docs", headers=KOPF).get_data(as_text=True)
    assert "/api/openapi.json" in seite and "http" not in seite.replace("http-equiv", "")   # nichts aus dem Internet
    assert api.roh.get("/api/docs/swagger-ui-bundle.js", headers=KOPF).status_code == 200
    assert api.roh.get("/api/docs/../../app.py", headers=KOPF).status_code == 404
