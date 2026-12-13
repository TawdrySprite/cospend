"""
Menü „Eintragen“: Beträge in jeder Schreibweise, Spendeneinnahmen und Spendenausgaben.

Jeder Test hier bedient die Oberfläche wie ein Mensch (über den Flask-Testclient, durch alle Schichten).
Verbotenes muss mit einer verständlichen Meldung abgelehnt werden, und in der Datenbank ändert sich dann nichts.
Gemeinsame Startdaten: conftest.py (Fixture c: Anna, Ben, Carla, Einkauf, Hausprojekt, Januar 2027).
"""

from fractions import Fraction

import pytest

from wg_kasse import bericht, datenbank as dbm, migrationen
from wg_kasse.logik import euro, kontostaende, kontrolle

from tests.oberflaeche.hilfen import ausgabe, db, geldeingang, schnappschuss, seite, spendeneinnahme


@pytest.mark.parametrize("text", ["0", "0,00", "-0", "abc", "12,3,4", ""])
def test_unsinnige_betraege_werden_abgelehnt(c, text):
    vorher = schnappschuss(c)
    s = ausgabe(c, text)
    assert "nichts gespeichert" in s
    assert schnappschuss(c) == vorher


@pytest.mark.parametrize("text", ["1.234", "12,345", "0,001"])
def test_mehr_als_zwei_nachkommastellen_werden_abgelehnt(c, text):
    """BEFUND 4 (behoben): '1.234' (gemeint: tausend…) wurde still als 1,234 € gespeichert."""
    s = ausgabe(c, text)
    assert "nichts gespeichert" in s and "mehr als zwei Nachkommastellen" in s


@pytest.mark.parametrize("text, erwartet", [("1.234,00", 1234), ("1234", 1234), ("12.5", Fraction(25, 2)),
                                            ("−7,50", Fraction(-15, 2))])
def test_erlaubte_schreibweisen(text, erwartet):
    assert euro(text) == erwartet


@pytest.mark.parametrize("text", ["NaN", "Infinity", "1e3", "12,3,4"])
def test_unsinn_als_betrag_ergibt_meldung_statt_absturz(c, text):
    """BEFUND 5 (behoben): 'NaN' / 'Infinity' ließ die Seite abstürzen, '1e3' wurde als 1000 € gelesen."""
    assert "nichts gespeichert" in ausgabe(c, text)


def test_verschleiss_darf_feiner_als_cent_sein(c):
    seite(c.post("/neues-fahrzeug", data={"aktion": "fahrzeug", "name": "Bus", "kategorie": "Auto (Micra)", "km_start": "1",
                                "halter": "Anna", "verschleiss": "0,035"}))
    assert db(c).execute("SELECT verschleiss_pro_km FROM fahrzeuge").fetchone()[0] == "7/200"


def test_negative_einnahme_abgelehnt(c):
    s = geldeingang(c, datum=["3"], betrag=["-5"], von=["GmbH"], kategorie=["Einkauf"])
    assert "Einnahmen müssen positiv sein" in s
    assert db(c).execute("SELECT COUNT(*) FROM einnahmen").fetchone()[0] == 0


DIREKT = "direkt vom Revolut-Konto"


def spendenausgabe(c, wer, betrag, kategorie="", datum="2", kommentar=""):
    """Maske Spendenausgaben: eine Person (bekommt es erstattet) – oder „direkt vom Revolut-Konto“. Tag Pflicht."""
    return seite(c.post("/eintragen/spendenausgaben", data={
        "monat": "2027-01", "datum": [datum], "wer": [wer], "kategorie": [kategorie], "betrag": [betrag],
        "kommentar": [kommentar]}, follow_redirects=True))


def test_aus_spenden_bezahlt(c):
    """Anna legt 40 € aus, die Spenden tragen alles: Anna +40, Spendentopf −40, Revolut unverändert."""
    vorher = kontostaende(dbm.laden(db(c)))
    s = spendenausgabe(c, "Anna", "40", "Hausprojekt", kommentar="Werkzeug")
    assert "1 Spendenausgaben gespeichert" in s and "Werkzeug" in s
    buch = dbm.laden(db(c))
    nachher = kontostaende(buch)
    assert nachher["Anna"] == vorher["Anna"] + 40 and nachher["Spendentopf"] == vorher["Spendentopf"] - 40
    assert nachher["Ben"] == vorher["Ben"] and nachher["Carla"] == vorher["Carla"]
    assert kontrolle(buch) == euro("129,50")                              # über Revolut ist nichts geflossen
    # Bearbeiten: bleibt ganz aus dem Spendentopf
    nr = db(c).execute("SELECT id FROM ausgaben").fetchone()["id"]
    seite(c.post(f"/aendern/spendenausgaben/{nr}", data={"monat": "2027-01", "tabelle": "ausgaben", "datum": "5",
                                                         "wer": "Ben", "kategorie": "", "betrag": "45",
                                                         "kommentar": "Werkzeug"}))
    nachher = kontostaende(dbm.laden(db(c)))
    assert nachher["Ben"] == vorher["Ben"] + 45 and nachher["Spendentopf"] == vorher["Spendentopf"] - 45
    assert tuple(db(c).execute("SELECT kategorie, datum FROM ausgaben").fetchone()) == ("(ohne Kategorie)", "2027-01-05")


def test_auszahlung_direkt_vom_spendenkonto(c):
    """„direkt vom Revolut-Konto“: Geld verlässt das Revolut-Konto, niemand aus der WG hat ausgelegt."""
    s = spendenausgabe(c, DIREKT, "30", datum="3", kommentar="an Tafel e. V.")
    assert "1 Spendenausgaben gespeichert" in s and "an Tafel e. V." in s
    buch = dbm.laden(db(c))
    stand = kontostaende(buch)
    assert stand["Spendentopf"] == 70 and stand["Anna"] == 50
    assert kontrolle(buch) == euro("99,50")                               # Revolut 30 € weniger
    zeile = dbm.kontobuch(db(c))[1][-1]
    assert zeile["art"] == "Auszahlung aus Spenden" and zeile["betrag"] == -30 and zeile["saldo"] == euro("99,50")
    # steht unter Spendenausgaben, nicht unter Ausgaben oder Geldeingängen
    assert "an Tafel" not in seite(c.get("/eintragen/geldeingaenge"))
    assert "an Tafel" not in seite(c.get("/eintragen/ausgaben"))
    # Bearbeiten: Betrag ändern; Wechsel auf eine Person geht nicht (andere Tabelle)
    nr = db(c).execute("SELECT id FROM spenden").fetchone()["id"]
    daten = {"monat": "2027-01", "tabelle": "spenden", "datum": "4", "wer": DIREKT, "kategorie": "Einkauf",
             "betrag": "35", "kommentar": "an Tafel e. V."}
    seite(c.post(f"/aendern/spendenausgaben/{nr}", data=daten))
    zeile = dict(db(c).execute("SELECT * FROM spenden").fetchone())
    assert zeile["betrag"] == "-35" and zeile["kategorie"] == "Einkauf" and zeile["datum"] == "2027-01-04"
    s = seite(c.post(f"/aendern/spendenausgaben/{nr}", data={**daten, "wer": "Anna"}, follow_redirects=True))
    assert "Das geht beim Bearbeiten nicht" in s


@pytest.mark.parametrize("wer, betrag, datum, meldung", [
    ("direkt vom Revolut-Konto", "30", "", "Tag"),               # Tag fehlt
    ("Anna", "30", "", "Tag"),                                # auch bei einer Person
    ("Anna", "-30", "3", "ohne Minus"),
    ("", "30", "3", "Wer hat bezahlt"),
])
def test_spendenausgaben_falsche_eingaben(c, wer, betrag, datum, meldung):
    vorher = schnappschuss(c)
    s = spendenausgabe(c, wer, betrag, datum=datum)
    assert "nichts gespeichert" in s and meldung in s
    assert schnappschuss(c) == vorher


def test_spendeneinnahmen_ohne_minus(c):
    s = spendeneinnahme(c, datum=["3"], betrag=["-5"])
    assert "immer ein Plus" in s and "gehört unter Spendenausgaben" in s
    assert db(c).execute("SELECT COUNT(*) FROM spenden").fetchone()[0] == 0


def test_ohne_kategorie_nur_bei_spendenausgaben_und_nie_in_auswahl_oder_statistik(c):
    s = ausgabe(c, kategorie="(ohne Kategorie)")
    assert "nichts gespeichert" in s
    spendenausgabe(c, "Anna", "40")                                       # ohne Kategorie
    spendenausgabe(c, DIREKT, "25", "Hausprojekt", datum="5")             # direkt, mit Kategorie
    spendenausgabe(c, DIREKT, "7", datum="6")                             # direkt, ohne Kategorie
    for pfad in ["/eintragen/ausgaben", "/eintragen/geldeingaenge", "/eintragen/spendenausgaben", "/anteile",
                 "/personen", "/statistik"]:
        assert "(ohne Kategorie)" not in seite(c.get(pfad)), pfad      # Anzeige: leer statt Platzhalter
    je = bericht.ausgaben_je_kategorie(dbm.laden(db(c)), ["2027-01"])
    assert je == {"Hausprojekt": {"2027-01": 25}}                         # nur die mit Kategorie
    s = seite(c.get("/eintragen/spendenausgaben"))
    assert s.count(f"{DIREKT}</td>") == 2


def test_alte_datenbank_wird_erweitert_mit_sicherung(tmp_path):
    """Eine Datenbank aus der Version vor dem 02.12.2026 (ohne Kategorie bei Spenden) wird beim Öffnen
    automatisch erweitert; vorher entsteht eine Sicherung, alte Einträge bleiben erhalten."""
    import sqlite3
    pfad = tmp_path / "alt.db"
    alt = sqlite3.connect(pfad)
    alt.executescript(migrationen.SCHEMA_V1)          # Schema von Version 1.0.0
    alt.execute("INSERT INTO einstellungen VALUES ('startmonat', '2027-01')")
    alt.execute("INSERT INTO spenden (datum, betrag, spender, zweck) VALUES ('2027-01-03', '20', 'Gast', '')")
    alt.commit()
    assert "kategorie" not in {z[1] for z in alt.execute("PRAGMA table_info(spenden)")}
    alt.close()
    d = dbm.oeffnen(str(pfad))
    assert "kategorie" in {z["name"] for z in d.execute("PRAGMA table_info(spenden)")}
    assert dbm.laden(d).spenden[0].betrag == 20
    assert list((tmp_path / "sicherungen").glob("*vor-programm-update.db"))
    d.close()
    dbm.oeffnen(str(pfad)).close()                                        # zweites Öffnen: keine neue Sicherung
    assert len(list((tmp_path / "sicherungen").glob("*.db"))) == 1
