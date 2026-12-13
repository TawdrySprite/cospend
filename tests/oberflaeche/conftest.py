"""
Gemeinsame Startdaten der Oberflächen-Tests (pytest gibt sie jedem Test, der sie als Parameter nennt):
  c                     Kasse ab Januar 2027: Anna, Ben, Carla; Kategorien Einkauf, Hausprojekt; alle Anteile 100
  mit_micra             dazu das Fahrzeug Micra (km-Stand 1000)
  micra_mit_abrechnung  dazu eine Fahrt und Tankung im Januar (abgerechnet) und eine Fahrt im Februar
"""

from datetime import date

import pytest

from wg_kasse import datenbank as dbm
from wg_kasse.app import create_app
from wg_kasse.auto import Fahrt, Tankung
from wg_kasse.logik import euro

from tests.oberflaeche.hilfen import db, seite


@pytest.fixture
def c(tmp_path):
    app = create_app(tmp_path / "kasse.db")
    client = app.test_client()
    client.db_pfad = str(tmp_path / "kasse.db")
    client.post("/personen", data={"aktion": "start", "startmonat": "2027-01", "spendentopf": "100"})
    client.post("/personen", data={"aktion": "personen", "name": ["Anna", "Ben", "Carla"],
                                      "startsaldo": ["50", "", "-20,5"]})
    client.post("/kategorien", data={"aktion": "kategorien", "kategorien": "Einkauf\nHausprojekt\nAuto (Micra)"})
    felder = {f"{p}|{k}": "100" for p in ["Anna", "Ben", "Carla"] for k in ["Einkauf", "Hausprojekt"]}
    client.post("/anteile", data={"monat": "2027-01", **felder})
    return client


@pytest.fixture
def mit_micra(c):
    s = seite(c.post("/neues-fahrzeug", data={"aktion": "fahrzeug", "name": "Micra", "kategorie": "Auto (Micra)",
                                           "km_start": "1000"}, follow_redirects=True))
    assert "Fahrzeug Micra angelegt" in s
    return c


@pytest.fixture
def micra_mit_abrechnung(mit_micra):
    """Micra: Januar Anna 100 km, Ben tankt 50 € – Januar abgerechnet (gebucht). Februar Carla 100 km."""
    d = db(mit_micra)
    dbm.fahrt_eintragen(d, "Micra", Fahrt(date(2027, 1, 1), 1100, ["Anna"]))
    dbm.tankung_eintragen(d, "Micra", Tankung(date(2027, 1, 1), euro("50"), "Ben"))
    dbm.auto_abrechnen(d, "Micra", "2027-01", "2027-01")
    dbm.fahrt_eintragen(d, "Micra", Fahrt(date(2027, 2, 1), 1200, ["Carla"]))
    return mit_micra
