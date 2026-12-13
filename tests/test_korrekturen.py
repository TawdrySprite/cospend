"""
Korrekturen (Wunsch der WG, v1.1): Einzugsmonat ändern, Anteil zurücknehmen, Kategorie umbenennen,
Haken „im Fahrtenbuch auswählbar“, Listen mit den neuesten Einträgen oben.

Jede Korrektur wird vor dem Speichern nachgerechnet (Probe). Verbotenes wird mit einer verständlichen
Meldung abgelehnt, und in der Datenbank ändert sich dann nichts.
"""

import json
from datetime import date

import pytest

from wg_kasse import datenbank as dbm, migrationen
from wg_kasse.auto import Fahrt, Fahrzeug
from wg_kasse.logik import Ausgabe, Fehler, euro, kontostaende
from tests.test_grenzfaelle import ausgabe, c, db, geldeingang, schnappschuss, seite  # noqa: F401  (c = Fixture)


def anteile_von(c, person):
    return sorted((z["kategorie"], z["gueltig_ab"], z["wert"])
                  for z in db(c).execute("SELECT * FROM anteile WHERE person = ?", (person,)))


# ----------------------------------------------------------------------------- Einzugsmonat

def test_einzug_spaeter_anteile_wandern_mit(c):
    """Dora wird mit Einzug 2027-01 angelegt, zieht aber erst 2027-03 ein."""
    d = db(c)
    dbm.person_anlegen(d, "Dora")
    dbm.anteile_setzen(d, [("Dora", "Einkauf", 100), ("Dora", "Hausprojekt", 100)], "2027-01")
    dbm.anteile_setzen(d, [("Dora", "Einkauf", 50)], "2027-02")              # später geändert
    s = seite(c.post("/personen", data={"aktion": "einzug", "name": "Dora", "monat": "2027-03"},
                     follow_redirects=True))
    assert "eingezogen jetzt ab 2027-03" in s
    assert dbm.laden(db(c)).personen[-1].eingezogen == "2027-03"
    # je Kategorie gilt der zuletzt eingetragene Wert ab dem neuen Einzug
    assert anteile_von(c, "Dora") == [("Einkauf", "2027-03", 50), ("Hausprojekt", "2027-03", 100)]
    assert dbm.protokoll(db(c))[-1]["aktion"] == "Einzugsmonat geändert"
    # Januar-Einkauf trägt Dora jetzt nicht mehr mit
    ausgabe(c, "30")
    assert kontostaende(dbm.laden(db(c)))["Dora"] == 0


def test_einzug_frueher(c):
    d = db(c)
    dbm.person_anlegen(d, "Dora", eingezogen="2027-03")
    dbm.anteile_setzen(d, [("Dora", "Einkauf", 100)], "2027-03")
    dbm.person_einzug_aendern(d, "Dora", "2027-02")
    assert anteile_von(c, "Dora") == [("Einkauf", "2027-02", 100)]
    ausgabe(c, "40", monat="2027-02")                                          # 4 Personen à 10
    assert kontostaende(dbm.laden(db(c)))["Dora"] == -10


@pytest.mark.parametrize("monat, meldung", [("2027-01", "schon ab 2027-01"), ("2026-12", "vor dem Startmonat")])
def test_einzug_falsch(c, monat, meldung):
    vorher = schnappschuss(c)
    s = seite(c.post("/personen", data={"aktion": "einzug", "name": "Anna", "monat": monat}, follow_redirects=True))
    assert meldung in s
    assert schnappschuss(c) == vorher


def test_einzug_nur_solange_offen(c):
    dbm.monat_abschliessen(db(c), "2027-01")
    vorher = schnappschuss(c)
    s = seite(c.post("/personen", data={"aktion": "einzug", "name": "Anna", "monat": "2027-02"}, follow_redirects=True))
    assert "solange die betroffenen Monate offen sind" in s
    assert schnappschuss(c) == vorher
    assert "Einzugsmonat…" not in seite(c.get("/personen"))                    # Knopf gibt es dann auch nicht


def test_einzug_probe_verhindert_ausgabe_ohne_traeger(c):
    """Nur Dora trägt „Garten“ und hat im Januar dafür bezahlt: ihr Einzug nach hinten wird abgelehnt."""
    d = db(c)
    dbm.kategorie_anlegen(d, "Garten")
    dbm.person_anlegen(d, "Dora")
    dbm.anteile_setzen(d, [("Dora", "Garten", 100)], "2027-01")
    dbm.ausgabe_eintragen(d, Ausgabe("2027-01", euro("20"), "Anna", "Garten"))
    vorher = schnappschuss(c)
    with pytest.raises(Fehler, match="nicht mehr verteilt werden"):
        dbm.person_einzug_aendern(db(c), "Dora", "2027-02")
    assert schnappschuss(c) == vorher


# ----------------------------------------------------------------------------- Anteil zurücknehmen

def test_anteil_zuruecknehmen(c):
    seite(c.post("/anteile", data={"monat": "2027-02", "Anna|Einkauf": "0", "Anna|Hausprojekt": "100",
                                   **{f"{p}|{k}": "100" for p in ("Ben", "Carla") for k in ("Einkauf", "Hausprojekt")}}))
    s = seite(c.get("/anteile?monat=2027-02"))
    assert "Änderungen in offenen Monaten" in s and "zurücknehmen" in s
    s = seite(c.post("/anteile", data={"aktion": "zuruecknehmen", "monat": "2027-02", "person": "Anna",
                                       "kategorie": "Einkauf", "gueltig_ab": "2027-02"}, follow_redirects=True))
    assert "zurückgenommen" in s
    assert anteile_von(c, "Anna") == [("Einkauf", "2027-01", 100), ("Hausprojekt", "2027-01", 100)]
    assert dbm.protokoll(db(c))[-1]["aktion"] == "Anteil zurückgenommen"


def test_anteil_im_abgeschlossenen_monat_nicht_zuruecknehmbar(c):
    dbm.monat_abschliessen(db(c), "2027-01")
    assert dbm.anteile_in_offenen_monaten(db(c)) == []
    with pytest.raises(Fehler, match="abgeschlossen"):
        dbm.anteil_loeschen(db(c), "Anna", "Einkauf", "2027-01")


def test_anteil_zuruecknehmen_mit_probe(c):
    """Nimmt man den einzigen Anteil einer Kategorie zurück, für die schon bezahlt wurde: abgelehnt."""
    d = db(c)
    dbm.kategorie_anlegen(d, "Garten")
    dbm.anteile_setzen(d, [("Ben", "Garten", 100)], "2027-01")
    dbm.ausgabe_eintragen(d, Ausgabe("2027-01", euro("20"), "Anna", "Garten"))
    with pytest.raises(Fehler, match="nicht mehr verteilt werden"):
        dbm.anteil_loeschen(db(c), "Ben", "Garten", "2027-01")


# ----------------------------------------------------------------------------- Kategorie umbenennen

def test_kategorie_umbenennen_ueberall(c):
    d = db(c)
    dbm.fahrzeug_anlegen(d, Fahrzeug("Micra", "Auto (Micra)", 1000))
    ausgabe(c, "30", kategorie="Hausprojekt")
    geldeingang(c, datum=["3"], von=["GmbH"], betrag=["12"], kategorie=["Hausprojekt"])
    seite(c.post("/eintragen/ausgaben", data={"monat": "2027-01", "wer": ["Spendenkonto (direkt)"],
                                              "kategorie": ["Hausprojekt"], "betrag": ["5"], "aus_spenden": ["ja"],
                                              "datum": ["4"], "kommentar": [""]}))
    dbm.fahrt_eintragen(db(c), "Micra", Fahrt(date(2027, 1, 5), 1100, ["Anna", "Hausprojekt"]))
    dbm.auto_abrechnen(db(c), "Micra", "2027-01", "2027-01")        # Teile mit Schlüssel Hausprojekt
    dbm.monat_abschliessen(db(c), "2027-01")                         # auch in abgeschlossenen Monaten
    vorher = kontostaende(dbm.laden(db(c)))
    reihenfolge = dbm.aktive_kategorien(db(c))
    s = seite(c.post("/kategorien", data={"aktion": "kategorie_umbenennen", "name": "Hausprojekt",
                                           "neuer_name": " Haus "}, follow_redirects=True))
    assert "heißt jetzt „Haus“" in s
    assert kontostaende(dbm.laden(db(c))) == vorher
    assert dbm.aktive_kategorien(db(c)) == [("Haus" if k == "Hausprojekt" else k) for k in reihenfolge]  # Platz bleibt
    alles = json.dumps({t: [dict(z) for z in db(c).execute(f"SELECT * FROM {t}")]
                        for t in ("anteile", "ausgaben", "einnahmen", "spenden", "fahrten", "kategorien")},
                       ensure_ascii=False)
    assert "Hausprojekt" not in alles and '"Haus"' in alles
    assert db(c).execute("PRAGMA foreign_key_check").fetchall() == []


def test_fahrzeug_kategorie_umbenennen(c):
    dbm.fahrzeug_anlegen(db(c), Fahrzeug("Micra", "Auto (Micra)", 1000))
    dbm.kategorie_umbenennen(db(c), "Auto (Micra)", "Micra-Kosten")
    assert db(c).execute("SELECT kategorie FROM fahrzeuge").fetchone()[0] == "Micra-Kosten"


@pytest.mark.parametrize("neu, meldung", [("Einkauf", "gibt es schon"), ("Anna", "Name einer Person"),
                                          ("", "nicht erlaubt"), ("Spendentopf", "nicht erlaubt"),
                                          ("Hausprojekt", "derselbe")])
def test_kategorie_umbenennen_falsch(c, neu, meldung):
    vorher = schnappschuss(c)
    s = seite(c.post("/kategorien", data={"aktion": "kategorie_umbenennen", "name": "Hausprojekt",
                                           "neuer_name": neu}, follow_redirects=True))
    assert meldung in s
    assert schnappschuss(c) == vorher


# ----------------------------------------------------------------------------- Fahrtenbuch-Haken

def test_kategorie_nicht_im_fahrtenbuch(c):
    dbm.fahrzeug_anlegen(db(c), Fahrzeug("Micra", "Auto (Micra)", 1000))
    assert "<option>Einkauf</option>" in seite(c.get("/auto/Micra"))
    seite(c.post("/kategorien", data={"aktion": "kategorie_fahrtenbuch", "name": "Einkauf", "fahrtenbuch": "0"}))
    assert dbm.fahrtenbuch_kategorien(db(c)) == ["Hausprojekt"]
    s = seite(c.get("/auto/Micra"))
    assert "<option>Einkauf</option>" not in s and "<option>Hausprojekt</option>" in s
    s = seite(c.post("/auto/Micra", data={"teil": "fahrten", "eintragsmonat": "2027-01", "km_ende": ["1100"],
                                          "m1": ["Einkauf"], "m2": [""], "m3": [""], "m4": [""]}))
    assert "im Fahrtenbuch nicht auswählbar" in s
    assert db(c).execute("SELECT COUNT(*) FROM fahrten").fetchone()[0] == 0
    seite(c.post("/kategorien", data={"aktion": "kategorie_fahrtenbuch", "name": "Einkauf", "fahrtenbuch": "1"}))
    assert dbm.fahrtenbuch_kategorien(db(c)) == ["Einkauf", "Hausprojekt"]


def test_alte_datenbank_bekommt_fahrtenbuch_spalte(tmp_path):
    import sqlite3
    pfad = tmp_path / "alt.db"
    alt = sqlite3.connect(pfad)
    alt.executescript(migrationen.SCHEMA_V1)          # Schema von Version 1.0.0
    alt.execute("INSERT INTO einstellungen VALUES ('startmonat', '2027-01')")
    alt.execute("INSERT INTO kategorien (name) VALUES ('Einkauf')")
    alt.commit()
    alt.close()
    d = dbm.oeffnen(str(pfad))
    assert d.execute("SELECT fahrtenbuch FROM kategorien WHERE name = 'Einkauf'").fetchone()[0] == 1
    assert list((tmp_path / "sicherungen").glob("*vor-programm-update.db"))


# ----------------------------------------------------------------------------- Neueste oben

def test_fahrzeuglisten_neueste_oben(c):
    dbm.fahrzeug_anlegen(db(c), Fahrzeug("Micra", "Auto (Micra)", 1000))
    seite(c.post("/auto/Micra", data={"teil": "tankungen", "eintragsmonat": "2027-01", "bezahlt_von": ["Anna", "Ben"],
                                      "betrag": ["11", "22"], "kommentar": ["erste", "zweite"]}))
    s = seite(c.get("/auto/Micra?teil=tankungen"))
    assert s.index("zweite") < s.index("erste")
