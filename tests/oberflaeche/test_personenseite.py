"""
Menü „Personen“: Startwerte, Personen anlegen, umbenennen, Einzug, Auszug, Endabrechnung, Löschen.

Jeder Test hier bedient die Oberfläche wie ein Mensch (über den Flask-Testclient, durch alle Schichten).
Verbotenes muss mit einer verständlichen Meldung abgelehnt werden, und in der Datenbank ändert sich dann nichts.
Gemeinsame Startdaten: conftest.py (Fixture c: Anna, Ben, Carla, Einkauf, Hausprojekt, Januar 2027).
"""

import json
from datetime import date

import pytest

from wg_kasse import datenbank as dbm
from wg_kasse.auto import Fahrt, Fahrzeug, Tankung
from wg_kasse.logik import Ausgabe, euro, Fehler, kontostaende, Zahlung

from tests.oberflaeche.hilfen import anteile_von, ausgabe, db, geldeingang, schnappschuss, seite


def test_startwerte_und_startbestand_unter_personen(c):
    seite(c.post("/personen", data={"aktion": "start", "startmonat": "2027-01", "spendentopf": "120"}))
    assert dbm.einstellung(db(c), "spendentopf_start") == str(euro("120"))
    s = seite(c.get("/personen"))
    assert "149,50 €" in s and "Unterkonto" not in s                       # 50 − 20,50 + 120; nur ein Konto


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


def test_personen_und_kategorien_anlegen_ganz_oder_gar_nicht(c):
    """BEFUND 8 (behoben): bei einem doppelten Namen wurden die anderen trotzdem angelegt."""
    s = seite(c.post("/personen", data={"aktion": "personen", "name": ["Dora", "Anna"], "startsaldo": ["", ""]},
                     follow_redirects=True))
    assert "gibt es schon" in s
    s = seite(c.post("/personen", data={"aktion": "personen", "name": ["Dora", "Dora"], "startsaldo": ["", ""]},
                     follow_redirects=True))
    assert "gibt es schon" in s
    s = seite(c.post("/personen", data={"aktion": "personen", "name": ["Dora", "Emil"], "startsaldo": ["", "x"]},
                     follow_redirects=True))
    assert "kein gültiger Betrag" in s
    assert [p.name for p in dbm.laden(db(c)).personen] == ["Anna", "Ben", "Carla"]
    s = seite(c.post("/kategorien", data={"aktion": "kategorien", "kategorien": "Garten\nEinkauf"},
                     follow_redirects=True))
    assert "gibt es schon" in s and "Garten" not in dbm.aktive_kategorien(db(c))


def test_doppelte_person_und_kategorie_ergeben_meldung_statt_absturz(c):
    s = seite(c.post("/personen", data={"aktion": "personen", "name": ["Anna"], "startsaldo": [""]},
                     follow_redirects=True))
    assert "meldung fehler" in s
    s = seite(c.post("/kategorien", data={"aktion": "kategorien", "kategorien": "Einkauf"}, follow_redirects=True))
    assert "meldung fehler" in s


def alle_texte_ausser_protokoll(c) -> str:
    d = db(c)
    tabellen = [z[0] for z in d.execute("SELECT name FROM sqlite_master WHERE type = 'table' AND name != 'protokoll'")]
    return json.dumps({t: [dict(z) for z in d.execute(f"SELECT * FROM {t}")] for t in tabellen}, ensure_ascii=False)


def test_umbenennen_ueberall_und_kontostaende_gleich(mit_micra):
    c = mit_micra
    d = db(c)
    ausgabe(c, "30", wer="Anna")
    ausgabe(c, "12", wer="Anna", aus_spenden="ja")
    geldeingang(c, datum=["3"], von=["Anna"], betrag=["20"])
    dbm.fahrt_eintragen(d, "Micra", Fahrt(date(2027, 1, 1), 1100, ["Anna", "Hausprojekt"]))
    dbm.auto_stapel_eintragen(d, "Micra", [Tankung(date(2027, 1, 1), euro("40"), "Anna")])
    d.execute("UPDATE fahrzeuge SET halter = 'Anna'")
    d.commit()
    dbm.monat_abschliessen(d, "2027-01")                                  # auch abgeschlossene Monate
    vorher = kontostaende(dbm.laden(db(c)))
    s = seite(c.post("/personen", data={"aktion": "umbenennen", "name": "Anna", "neuer_name": " Anne "},
                     follow_redirects=True))
    assert "Anna heißt jetzt Anne" in s
    nachher = kontostaende(dbm.laden(db(c)))
    assert nachher["Anne"] == vorher["Anna"] and "Anna" not in nachher
    assert {k: v for k, v in nachher.items() if k != "Anne"} == {k: v for k, v in vorher.items() if k != "Anna"}
    text = alle_texte_ausser_protokoll(c)
    assert '"Anna"' not in text, text[max(0, text.find('"Anna"') - 200):text.find('"Anna"') + 50]   # nirgends mehr
    assert text.count('"Anne"') >= 7
    assert db(c).execute("SELECT halter FROM fahrzeuge").fetchone()[0] == "Anne"
    eintrag = dbm.protokoll(db(c))[-1]
    assert eintrag["aktion"] == "Person umbenannt" and "Anna" in eintrag["alt"]
    assert any("Anna" in (z["neu"] or "") or z["was"] == "Anna" for z in dbm.protokoll(db(c))[:-1])   # altes Protokoll bleibt


@pytest.mark.parametrize("neu, meldung", [("Ben", "gibt es schon"), ("Einkauf", "Name einer Kategorie"),
                                          ("", "nicht erlaubt"), ("Spendentopf", "nicht erlaubt"),
                                          ("Anna", "derselbe")])
def test_umbenennen_falsch(c, neu, meldung):
    ausgabe(c, "30", wer="Anna")
    vorher = schnappschuss(c)
    s = seite(c.post("/personen", data={"aktion": "umbenennen", "name": "Anna", "neuer_name": neu},
                     follow_redirects=True))
    assert meldung in s
    assert schnappschuss(c) == vorher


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


def test_startsaldo_nach_abschluss_nicht_aenderbar(c):
    seite(c.post("/abschliessen", data={"monat": "2027-01"}))
    s = seite(c.post("/personen", data={"aktion": "startsaldo", "name": "Ben", "startsaldo": "99"},
                     follow_redirects=True))
    assert "nach dem ersten Monatsabschluss nicht mehr" in s
    assert "Startsaldo <input" not in seite(c.get("/personen"))


def test_auszug_trotz_ausgaben_im_folgemonat(c):
    """BEFUND 6 (behoben): Auszug wurde gespeichert, obwohl danach niemand die Ausgabe trägt."""
    d = db(c)
    dbm.kategorie_anlegen(d, "Annas Zimmer")
    dbm.anteil_setzen(d, "Anna", "Annas Zimmer", 100, "2027-01")
    ausgabe(c, "10", kategorie="Annas Zimmer", monat="2027-02")
    s = seite(c.post("/personen", data={"aktion": "auszug", "name": "Anna", "monat": "2027-01"}, follow_redirects=True))
    assert "Der Auszug von Anna wurde nicht gespeichert" in s
    assert dbm.laden(db(c)).personen[0].ausgezogen is None
    for pfad in ["/", "/monat", "/personen", "/statistik"]:
        assert c.get(pfad).status_code == 200, pfad


def test_geschlossenes_konto_auf_keinem_weg_bebuchbar(c):
    ausgabe(c, "30", wer="Ben")
    seite(c.post("/personen", data={"aktion": "auszug", "name": "Carla", "monat": "2027-01"}))
    seite(c.post("/abschliessen", data={"monat": "2027-01"}))
    d = db(c)
    dbm.zahlung_eintragen(d, Zahlung("Carla", date(2027, 2, 1), euro("30,50")))
    seite(c.post("/personen", data={"aktion": "endabrechnung", "name": "Carla"}))
    assert dbm.laden(db(c)).personen[2].endabgerechnet == "2027-02"
    vorher = schnappschuss(c)
    geldeingang(c, "2027-02", datum=["2"], von=["Carla"], betrag=["5"])       # getippt: trotzdem erkannt
    ausgabe(c, "5", wer="Carla", monat="2027-02")
    nr = db(c).execute("SELECT id FROM ausgaben").fetchone()["id"]          # Januar-Ausgabe (Carla trug mit)
    seite(c.post("/stornieren", data={"tabelle": "ausgaben", "nr": nr, "grund": "x"}))
    assert schnappschuss(c) == vorher
    # Carla taucht in keiner Auswahlliste mehr auf
    assert "<option>Carla</option>" not in seite(c.get("/eintragen/ausgaben"))
    assert '<option value="Carla">' not in seite(c.get("/eintragen/geldeingaenge"))


def test_endabrechnung_erst_nach_abschluss_des_auszugsmonats(c):
    seite(c.post("/personen", data={"aktion": "auszug", "name": "Ben", "monat": "2027-01"}))
    s = seite(c.post("/personen", data={"aktion": "endabrechnung", "name": "Ben"}, follow_redirects=True))
    assert "erst, wenn der Auszugsmonat" in s


def test_endabrechnung_mit_offenen_auto_km(c):
    d = db(c)
    dbm.fahrzeug_anlegen(d, Fahrzeug("Micra", "Auto (Micra)", 1000))
    dbm.fahrt_eintragen(d, "Micra", Fahrt(date(2027, 1, 1), 1010, ["Ben"]))
    seite(c.post("/personen", data={"aktion": "auszug", "name": "Ben", "monat": "2027-01"}))
    seite(c.post("/abschliessen", data={"monat": "2027-01"}))
    s = seite(c.get("/personen"))
    assert "10 km mit Micra noch nicht abgerechnet" in s and "Auto-Hinweis bewusst übergehen" in s
    s = seite(c.post("/personen", data={"aktion": "endabrechnung", "name": "Ben"}, follow_redirects=True))
    assert "noch nicht abgerechnete Fahrten" in s
    s = seite(c.post("/personen", data={"aktion": "endabrechnung", "name": "Ben", "auto_trotzdem": "on"},
                     follow_redirects=True))
    assert "Ben ist endabgerechnet" in s


def test_person_mit_buchungen_nicht_loeschbar(c):
    ausgabe(c, wer="Ben")
    assert "Ben gelöscht" not in seite(c.post("/personen", data={"aktion": "loeschen", "name": "Ben"},
                                              follow_redirects=True))
    assert len(dbm.laden(db(c)).personen) == 3
