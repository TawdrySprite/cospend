"""
Menü „Anteile“: Anteile setzen und zurücknehmen, Kategorien anlegen und umbenennen.

Jeder Test hier bedient die Oberfläche wie ein Mensch (über den Flask-Testclient, durch alle Schichten).
Verbotenes muss mit einer verständlichen Meldung abgelehnt werden, und in der Datenbank ändert sich dann nichts.
Gemeinsame Startdaten: conftest.py (Fixture c: Anna, Ben, Carla, Einkauf, Hausprojekt, Januar 2027).
"""

import json
from datetime import date

import pytest

from wg_kasse import datenbank as dbm
from wg_kasse.auto import Fahrt, Fahrzeug
from wg_kasse.logik import Ausgabe, euro, Fehler, kontostaende

from tests.oberflaeche.hilfen import anteile_von, ausgabe, db, geldeingang, schnappschuss, seite


def test_anteile_auf_null_trotz_ausgaben(c):
    """BEFUND 6 (behoben): wurde gespeichert – danach stürzten Übersicht, Monate, Personen, Statistik ab."""
    ausgabe(c)
    alle = {f"{p}|{k}": "100" for p in ["Anna", "Ben", "Carla"] for k in ["Einkauf", "Hausprojekt", "Auto (Micra)"]}
    vorher = schnappschuss(c)
    s = seite(c.post("/anteile", data={"monat": "2027-01", **alle, "Anna|Einkauf": "0", "Ben|Einkauf": "0",
                                       "Carla|Einkauf": "0", "Anna|Hausprojekt": "50"}))
    assert "Die Änderung der Anteile wurde nicht gespeichert" in s and "niemand einen Anteil" in s
    assert schnappschuss(c) == vorher                    # auch die gültige Hausprojekt-Änderung nicht (ganz oder gar nicht)
    assert 'value="50"' in s                             # Eingaben stehen noch da
    for pfad in ["/", "/monat", "/personen", "/statistik"]:
        assert c.get(pfad).status_code == 200, pfad


def test_anteile_ab_folgemonat_auf_null_ohne_ausgaben_dort_ist_erlaubt(c):
    ausgabe(c)                                                         # Januar-Ausgabe bleibt verteilbar
    alle = {f"{p}|{k}": "100" for p in ["Anna", "Ben", "Carla"] for k in ["Einkauf", "Hausprojekt", "Auto (Micra)"]}
    s = seite(c.post("/anteile", data={"monat": "2027-02", **alle, "Anna|Einkauf": "0", "Ben|Einkauf": "0",
                                       "Carla|Einkauf": "0"}, follow_redirects=True))
    assert "Anteil(e) ab 2027-02 geändert" in s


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


def test_kategorien_unter_anteile(c):
    s = seite(c.get("/anteile"))
    assert 'id="kategorien"' in s and "Kategorien anlegen" in s
    assert s.index("Änderungen speichern") < s.index('id="kategorien"')     # unter der Anteile-Tabelle
    antwort = c.post("/kategorien", data={"aktion": "kategorien", "kategorien": "Garten"})
    assert "/anteile" in antwort.headers["Location"] and antwort.headers["Location"].endswith("#kategorien")
    assert "Garten" in dbm.aktive_kategorien(db(c))
    s = seite(c.get(antwort.headers["Location"]))
    assert '<details class="aktion" id="kategorien" open>' in s            # nach dem Speichern aufgeklappt


def test_kategorie_umbenennen_ueberall(c):
    d = db(c)
    dbm.fahrzeug_anlegen(d, Fahrzeug("Micra", "Auto (Micra)", 1000))
    ausgabe(c, "30", kategorie="Hausprojekt")
    geldeingang(c, datum=["3"], von=["GmbH"], betrag=["12"], kategorie=["Hausprojekt"])
    seite(c.post("/eintragen/ausgaben", data={"monat": "2027-01", "wer": ["direkt vom Revolut-Konto"],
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
