"""
v2.2 – Einrichtung aufgeräumt (Daniel, 03.12.2026):
  - Menü: Aktueller Monat · Eintragen · Auto · Personen & Anteile · Kontobuch · Berichte · Backup
  - Personen: Startwerte oben, neue Person in der letzten Tabellenzeile, „Bearbeiten…“ je Person,
    Kontrolle Startbestand unten
  - Anteile: Kategorien unten
  - Auto: „+ Neues Fahrzeug“ in der Unterleiste, „Bearbeiten…“ auf der Fahrzeugseite
    (Name – Kategorie „Auto (Name)“ wandert mit –, Halter, Verschleiß, km-Stand zu Beginn, Löschen)
  - Backup: die Datensicherung als eigener Menüpunkt
"""

import re
from datetime import date
from pathlib import Path

import pytest

from wg_kasse import datenbank as dbm
from wg_kasse.auto import Fahrt, Tankung
from wg_kasse.logik import euro, kontostaende
from tests.test_grenzfaelle import c, db, mit_micra, schnappschuss, seite  # noqa: F401  (Fixtures)


def bearbeiten(c, name, **werte):
    """Fahrzeug über „Bearbeiten…“ ändern. Ohne Angabe bleiben die bisherigen Werte (wie im Formular)."""
    z = db(c).execute("SELECT * FROM fahrzeuge WHERE name = ?", (name,)).fetchone()
    daten = {"aktion": "aendern", "neuer_name": name, "km_start": str(z["km_start"]), "halter": z["halter"] or "",
             "verschleiss": "", **werte}
    return seite(c.post(f"/auto/{name}/bearbeiten", data=daten, follow_redirects=True))


@pytest.fixture
def micra_mit_abrechnung(mit_micra):
    """Micra: Januar Anna 100 km, Ben tankt 50 € – Januar abgerechnet (gebucht). Februar Carla 100 km."""
    d = db(mit_micra)
    dbm.fahrt_eintragen(d, "Micra", Fahrt(date(2027, 1, 1), 1100, ["Anna"]))
    dbm.tankung_eintragen(d, "Micra", Tankung(date(2027, 1, 1), euro("50"), "Ben"))
    dbm.auto_abrechnen(d, "Micra", "2027-01", "2027-01")
    dbm.fahrt_eintragen(d, "Micra", Fahrt(date(2027, 2, 1), 1200, ["Carla"]))
    return mit_micra


# ----------------------------------------------------------------------------- Menü und Seiten

def test_menue_neu_sortiert(c):
    s = seite(c.get("/"))
    oben = s.split("<nav>")[1].split("</nav>")[0]
    titel = re.findall(r'<a href="[^"]*"(?: class="aktiv")?>([^<]+)</a>', oben)
    assert titel == ["Aktueller Monat", "Eintragen", "Auto", "Personen &amp; Anteile", "Kontobuch", "Berichte", "Backup"]
    assert '<nav class="unter">' not in s                                   # einzelner Punkt: keine Unterleiste
    unter = seite(c.get("/statistik")).split('<nav class="unter">')[1].split("</nav>")[0]
    assert re.findall(r">([^<]+)</a>", unter) == ["Monatsberichte", "Zum Teilen", "Statistik", "Protokoll"]
    assert "Einrichtung" not in s


def test_backup(c):
    s = seite(c.get("/backup"))
    assert "Sicherung jetzt erstellen" in s and 'class="aktiv">Backup<' in s
    antwort = c.post("/sicherung")
    assert antwort.headers["Location"].endswith("/backup")
    assert list((Path(c.db_pfad).parent / "sicherungen").glob("*.db"))


# ----------------------------------------------------------------------------- Personen

def test_personen_seite_bearbeiten_statt_vieler_aktionen(c):
    s = seite(c.get("/personen"))
    assert s.count("<summary>Bearbeiten…</summary>") == 3                  # Anna, Ben, Carla
    for alt in ("<summary>Auszug…</summary>", "<summary>Umbenennen…</summary>", "<summary>Einzugsmonat…</summary>"):
        assert alt not in s
    assert "+ Hinzufügen" in s and "Kontrolle Startbestand" in s
    assert "Startwerte: Start 2027-01" in s                                 # vor dem 1. Abschluss änderbar


def test_person_in_der_letzten_zeile_hinzufuegen(c):
    s = seite(c.post("/personen", data={"aktion": "personen", "name": "Dora", "startsaldo": "12,5"},
                     follow_redirects=True))
    assert "1 Person(en) angelegt" in s
    dora = dbm.laden(db(c)).personen[-1]
    assert (dora.name, dora.startsaldo, dora.eingezogen) == ("Dora", euro("12,5"), "2027-01")


def test_person_hinzufuegen_falsch_getipptes_bleibt_stehen(c):
    vorher = schnappschuss(c)
    s = seite(c.post("/personen", data={"aktion": "personen", "name": "Anna", "startsaldo": "5"},
                     follow_redirects=True))
    assert "gibt es schon" in s
    assert 'form="neueperson" value="Anna"' in s and 'value="5"' in s
    assert schnappschuss(c) == vorher


def test_nach_dem_abschluss_ohne_startsaldo(c):
    dbm.monat_abschliessen(db(c), "2027-01")
    s = seite(c.get("/personen"))
    assert 'name="startsaldo" form="neueperson"' not in s                  # Feld gibt es nicht mehr
    assert "Startwerte: Start" not in s and "nicht mehr änderbar" in s
    s = seite(c.post("/personen", data={"aktion": "personen", "name": "Dora"}, follow_redirects=True))
    assert "eingezogen ab 2027-02" in s


def test_startwerte_und_startbestand_unter_personen(c):
    seite(c.post("/personen", data={"aktion": "start", "startmonat": "2027-01", "spendentopf": "120"}))
    assert dbm.einstellung(db(c), "spendentopf_start") == str(euro("120"))
    seite(c.post("/personen", data={"aktion": "unterkonto_start", "betrag": "70"}))
    assert dbm.unterkonto_start(db(c)) == euro("70")
    assert "Hauptkonto zum Start = 79,50 €" in seite(c.get("/personen"))  # 50 − 20,50 + 120 − 70


# ----------------------------------------------------------------------------- Kategorien unter Anteile

def test_kategorien_unter_anteile(c):
    s = seite(c.get("/anteile"))
    assert 'id="kategorien"' in s and "Kategorien anlegen" in s
    assert s.index("Änderungen speichern") < s.index('id="kategorien"')     # unter der Anteile-Tabelle
    antwort = c.post("/kategorien", data={"aktion": "kategorien", "kategorien": "Garten"})
    assert "/anteile" in antwort.headers["Location"] and antwort.headers["Location"].endswith("#kategorien")
    assert "Garten" in dbm.aktive_kategorien(db(c))
    s = seite(c.get(antwort.headers["Location"]))
    assert '<details class="aktion" id="kategorien" open>' in s            # nach dem Speichern aufgeklappt


# ----------------------------------------------------------------------------- Auto: Neues Fahrzeug

def test_neues_fahrzeug_fehler_behaelt_eingaben(c):
    s = seite(c.post("/neues-fahrzeug", data={"name": "Bus", "km_start": "abc", "verschleiss": "0,05"}))
    assert "als Zahl" in s and 'value="Bus"' in s and 'value="0,05"' in s
    assert db(c).execute("SELECT COUNT(*) FROM fahrzeuge").fetchone()[0] == 0


def test_neues_fahrzeug_fuehrt_zur_fahrzeugseite(c):
    antwort = c.post("/neues-fahrzeug", data={"name": "Bus", "km_start": "5"})
    assert antwort.headers["Location"].endswith("/auto/Bus")


# ----------------------------------------------------------------------------- Auto: Bearbeiten

def test_fahrzeug_umbenennen_kategorie_wandert_mit(micra_mit_abrechnung):
    c = micra_mit_abrechnung
    vorher = kontostaende(dbm.laden(db(c)))
    s = bearbeiten(c, "Micra", neuer_name="Flitzer")
    assert "Fahrzeug Flitzer geändert" in s and "Kategorie Auto (Micra) → Auto (Flitzer)" in s
    d = db(c)
    assert [tuple(z) for z in d.execute("SELECT name, kategorie FROM fahrzeuge")] == [("Flitzer", "Auto (Flitzer)")]
    for tabelle in ("fahrten", "tankungen", "auto_abrechnungen"):
        assert {z[0] for z in d.execute(f"SELECT fahrzeug FROM {tabelle}")} == {"Flitzer"}, tabelle
    assert "Auto (Micra)" not in dbm.aktive_kategorien(d) and "Auto (Flitzer)" in dbm.aktive_kategorien(d)
    gebucht = d.execute("SELECT kategorie, kommentar FROM ausgaben").fetchall()
    assert {z["kategorie"] for z in gebucht} == {"Auto (Flitzer)"}
    assert all(z["kommentar"].startswith("Micra:") for z in gebucht)       # gebuchte Texte bleiben
    assert kontostaende(dbm.laden(d)) == vorher                            # Probe: kein Cent anders
    assert dbm.protokoll(d)[-1]["aktion"] == "Fahrzeug geändert"
    unter = s.split('<nav class="unter">')[1].split("</nav>")[0]
    assert 'class="aktiv">Flitzer<' in unter and "Micra" not in unter
    # alles läuft unter dem neuen Namen weiter: Vorschau Februar und Aufheben der Januar-Abrechnung
    assert dbm.auto_vorschau(d, "Flitzer", "2027-02", "2027-02").km == {"Carla": 100}
    dbm.auto_abrechnung_aufheben(d, "Flitzer", "Test")
    assert d.execute("SELECT COUNT(*) FROM ausgaben").fetchone()[0] == 0


def test_kategorie_bleibt_wenn_sie_anders_heisst(c):
    seite(c.post("/neues-fahrzeug", data={"name": "Bus", "kategorie": "Busse", "km_start": "5"}))
    s = bearbeiten(c, "Bus", neuer_name="Kleinbus")
    assert "Kategorie" not in s.split("geändert:")[1].split(".")[0]          # nur der Name in der Meldung
    assert db(c).execute("SELECT kategorie FROM fahrzeuge").fetchone()[0] == "Busse"


def test_kategorie_bleibt_wenn_neue_schon_existiert(mit_micra):
    seite(mit_micra.post("/kategorien", data={"aktion": "kategorien", "kategorien": "Auto (Flitzer)"}))
    s = bearbeiten(mit_micra, "Micra", neuer_name="Flitzer")
    assert "Kategorie bleibt Auto (Micra)" in s
    assert db(mit_micra).execute("SELECT kategorie FROM fahrzeuge").fetchone()[0] == "Auto (Micra)"


def test_verschleiss_und_halter_gelten_ab_der_naechsten_abrechnung(micra_mit_abrechnung):
    c = micra_mit_abrechnung
    gebucht_vorher = [dict(z) for z in db(c).execute("SELECT * FROM ausgaben")]
    s = bearbeiten(c, "Micra", halter="Anna", verschleiss="0,05")
    assert "Halter keiner → Anna" in s and "Verschleiß keiner → 0,05 € je km" in s
    assert [dict(z) for z in db(c).execute("SELECT * FROM ausgaben")] == gebucht_vorher   # Januar unverändert
    februar = dbm.auto_vorschau(db(c), "Micra", "2027-02", "2027-02")
    assert februar.verschleiss == euro("5")                                # 100 km × 0,05 €
    # und wieder weg
    s = bearbeiten(c, "Micra", halter="", verschleiss="")
    assert dbm.auto_vorschau(db(c), "Micra", "2027-02", "2027-02").verschleiss == 0


@pytest.mark.parametrize("werte, meldung", [
    ({"verschleiss": "0,05"}, "braucht einen Halter"),
    ({"halter": "Zorro"}, "Unbekannte Person"),
    ({"neuer_name": ""}, "ausfüllen"),
    ({"neuer_name": "A/B"}, "Schrägstrich"),
    ({"km_start": "900"}, "noch keine Fahrt"),
    ({"km_start": "abc"}, "als Zahl"),
    ({}, "nichts geändert"),
])
def test_fahrzeug_bearbeiten_falsch(micra_mit_abrechnung, werte, meldung):
    c = micra_mit_abrechnung
    vorher = schnappschuss(c)
    s = bearbeiten(c, "Micra", **werte)
    assert meldung in s
    assert schnappschuss(c) == vorher


def test_fahrzeug_name_schon_vergeben(mit_micra):
    seite(mit_micra.post("/neues-fahrzeug", data={"name": "Bus", "km_start": "5"}))
    vorher = schnappschuss(mit_micra)
    assert "gibt es schon" in bearbeiten(mit_micra, "Micra", neuer_name="Bus")
    assert schnappschuss(mit_micra) == vorher


def test_km_start_nur_ohne_fahrten(mit_micra):
    s = seite(mit_micra.get("/auto/Micra"))
    assert "nicht mehr änderbar" not in s                                  # Eingabefeld statt fester Zahl
    bearbeiten(mit_micra, "Micra", km_start="1500")
    assert db(mit_micra).execute("SELECT km_start FROM fahrzeuge").fetchone()[0] == 1500
    dbm.fahrt_eintragen(db(mit_micra), "Micra", Fahrt(date(2027, 1, 1), 1600, ["Anna"]))
    assert "nicht mehr änderbar" in seite(mit_micra.get("/auto/Micra"))
