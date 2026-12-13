"""
Grenzfälle und Fehlerpfade: Was passiert bei falschen, ungewöhnlichen oder verbotenen Eingaben?

Jeder Test hier versucht absichtlich etwas, das NICHT gehen darf, und prüft:
  1. Die Seite stürzt nicht ab (kein "Internal Server Error"), sondern zeigt eine verständliche Meldung.
  2. In der Datenbank hat sich nichts verändert.
Tests mit "BEFUND" im Grund sind bekannte Fehler, die noch behoben werden (xfail = "erwartet rot").
"""

import json
from datetime import date
from fractions import Fraction

import pytest

from wg_kasse import auto, bericht
from wg_kasse import datenbank as dbm, migrationen
from wg_kasse.app import create_app
from wg_kasse.auto import Fahrt, Fahrzeug, Tankung
from wg_kasse.logik import Fehler, Zahlung, euro, kontostaende, kontrolle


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


def db(c):
    return dbm.oeffnen(c.db_pfad)


def seite(antwort):
    assert antwort.status_code in (200, 302), f"Seite abgestürzt: {antwort.status_code}"
    return antwort.get_data(as_text=True)


def ausgabe(c, betrag="30", wer="Anna", kategorie="Einkauf", monat="2027-01", aus_spenden=""):
    """Maske Ausgaben – mit aus_spenden="ja" die Maske Spendenausgaben (Tag 1)."""
    if aus_spenden:
        return seite(c.post("/eintragen/spendenausgaben", data={
            "monat": monat, "datum": ["1"], "wer": [wer], "kategorie": [kategorie], "betrag": [betrag],
            "kommentar": [""]}, follow_redirects=True))
    return seite(c.post("/eintragen/ausgaben", data={"monat": monat, "wer": [wer], "kategorie": [kategorie],
                                                     "betrag": [betrag], "kommentar": [""]},
                        follow_redirects=True))


def geldeingang(c, monat="2027-01", **spalten):
    """Maske Geldeingänge; jede Spalte als Liste (ein Wert je Zeile), fehlende Spalten bleiben leer."""
    n = len(spalten["betrag"])
    daten = {"monat": monat, **{f: [""] * n for f in ("datum", "von", "kategorie", "notiz")}, **spalten}
    return seite(c.post("/eintragen/geldeingaenge", data=daten, follow_redirects=True))


def spendeneinnahme(c, monat="2027-01", **spalten):
    """Maske Spendeneinnahmen; jede Spalte als Liste."""
    n = len(spalten["betrag"])
    daten = {"monat": monat, **{f: [""] * n for f in ("datum", "spender", "zweck")}, **spalten}
    return seite(c.post("/eintragen/spendeneinnahmen", data=daten, follow_redirects=True))


def schnappschuss(c):
    """Alles, was sich durch einen verbotenen Versuch NICHT ändern darf."""
    d = db(c)
    return {t: [dict(z) for z in d.execute(f"SELECT * FROM {t}")]
            for t in ("personen", "anteile", "ausgaben", "einnahmen", "zahlungen", "spenden", "umbuchungen",
                      "stornos", "monatsabschluesse", "fahrten", "tankungen", "auto_abrechnungen")}


# ----------------------------------------------------------------------------- Beträge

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


# ----------------------------------------------------------------------------- Spenden ausgeben

DIREKT = "Spendenkonto (direkt)"


def spendenausgabe(c, wer, betrag, kategorie="", datum="2", kommentar=""):
    """Maske Spendenausgaben: eine Person (bekommt es erstattet) – oder „Spendenkonto (direkt)“. Tag Pflicht."""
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
    """„Spendenkonto (direkt)“: Geld verlässt das Spenden-Unterkonto, niemand aus der WG hat ausgelegt."""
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
    ("Spendenkonto (direkt)", "30", "", "Tag"),               # Tag fehlt
    ("Anna", "30", "", "Tag"),                                # auch bei einer Person (v2.1)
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


# ----------------------------------------------------------------------------- Fahrzeug-Kategorien

@pytest.fixture
def mit_micra(c):
    s = seite(c.post("/neues-fahrzeug", data={"aktion": "fahrzeug", "name": "Micra", "kategorie": "Auto (Micra)",
                                           "km_start": "1000"}, follow_redirects=True))
    assert "Fahrzeug Micra angelegt" in s
    return c


# ----------------------------------------------------------------------------- Fahrzeuge anlegen (Einrichtung)

def test_fahrzeug_ohne_kategorie_bekommt_auto_name(c):
    s = seite(c.post("/neues-fahrzeug", data={"aktion": "fahrzeug", "name": "Bus", "kategorie": "", "km_start": "5"},
                     follow_redirects=True))
    assert "Kategorie „Auto (Bus)“" in s
    assert db(c).execute("SELECT kategorie FROM fahrzeuge WHERE name = 'Bus'").fetchone()[0] == "Auto (Bus)"
    assert "Auto (Bus)" in dbm.aktive_kategorien(db(c))


@pytest.mark.parametrize("daten, meldung", [
    ({"name": "Bus", "kategorie": "Einkauf"}, "wird schon für Ausgaben, Einnahmen oder Anteile benutzt"),
    ({"name": "Micra", "kategorie": ""}, "gibt es schon"),
    ({"name": "Bus", "kategorie": "Auto (Micra)"}, "gehört schon zum Fahrzeug Micra"),
    ({"name": "Bus", "kategorie": "", "km_start": "abc"}, "als Zahl"),
])
def test_fahrzeug_anlegen_falsch(mit_micra, daten, meldung):
    vorher = schnappschuss(mit_micra)
    anzahl = db(mit_micra).execute("SELECT COUNT(*) FROM kategorien").fetchone()[0]
    s = seite(mit_micra.post("/neues-fahrzeug", data={"aktion": "fahrzeug", "km_start": "5", **daten},
                             follow_redirects=True))
    assert meldung in s
    assert schnappschuss(mit_micra) == vorher
    assert db(mit_micra).execute("SELECT COUNT(*) FROM fahrzeuge").fetchone()[0] == 1
    assert db(mit_micra).execute("SELECT COUNT(*) FROM kategorien").fetchone()[0] == anzahl


def test_fahrzeug_loeschen_nur_ohne_eintraege(mit_micra):
    d = db(mit_micra)
    dbm.fahrt_eintragen(d, "Micra", Fahrt(date(2027, 1, 1), 1100, ["Anna"]))
    s = seite(mit_micra.post("/auto/Micra/bearbeiten", data={"aktion": "loeschen"}, follow_redirects=True))
    assert "hat schon Einträge" in s
    assert "Bearbeiten…" in s and 'value="loeschen"' not in s              # Löschen wird gar nicht angeboten
    seite(mit_micra.post("/neues-fahrzeug", data={"aktion": "fahrzeug", "name": "Bus", "kategorie": "", "km_start": "5"}))
    assert 'value="loeschen"' in seite(mit_micra.get("/auto/Bus"))
    s = seite(mit_micra.post("/auto/Bus/bearbeiten", data={"aktion": "loeschen"}, follow_redirects=True))
    assert "Fahrzeug Bus gelöscht" in s
    assert [z[0] for z in db(mit_micra).execute("SELECT name FROM fahrzeuge")] == ["Micra"]


def test_menue_auto_zeigt_jedes_fahrzeug(mit_micra):
    seite(mit_micra.post("/neues-fahrzeug", data={"aktion": "fahrzeug", "name": "Bus", "kategorie": "", "km_start": "5"}))
    s = seite(mit_micra.get("/auto/Bus"))
    unter = s.split('<nav class="unter">')[1].split("</nav>")[0]
    reihenfolge = ("Micra", "Bus", "Gemeinsame Abrechnung", "+ Neues Fahrzeug")
    assert [t for t in reihenfolge if t in unter] == list(reihenfolge)
    assert unter.index("Gemeinsame Abrechnung") < unter.index("+ Neues Fahrzeug")   # „+“ neben der Abrechnung
    assert 'class="aktiv">Bus<' in unter
    neu = seite(mit_micra.get("/neues-fahrzeug"))
    assert 'class="aktiv">+ Neues Fahrzeug<' in neu and "Fahrzeug anlegen" in neu


# ----------------------------------------------------------------------------- Fahrtenbuch: km Anfang, "Für wen"

def fahrten_posten(c, **felder):
    daten = {"teil": "fahrten", "eintragsmonat": "2027-01", **felder}
    return seite(c.post("/auto/Micra", data=daten, follow_redirects=True))


@pytest.mark.parametrize("anfang, meldung", [("1050", "fehlen 50 km"), ("990", "überschneiden sich"),
                                             ("abc", "kein km-Stand")])
def test_km_anfang_muss_zum_ende_der_vorigen_fahrt_passen(mit_micra, anfang, meldung):
    s = fahrten_posten(mit_micra, km_anfang=[anfang], km_ende=["1100"], m1=["Anna"])
    assert "nichts gespeichert" in s and meldung in s
    assert db(mit_micra).execute("SELECT COUNT(*) FROM fahrten").fetchone()[0] == 0


def test_km_anfang_passend_oder_leer_und_innerhalb_der_tabelle(mit_micra):
    s = fahrten_posten(mit_micra, km_anfang=["1000", "", "1100"], km_ende=["1060", "1100", "1150"],
                       m1=["Anna", "Ben", "Carla"])
    assert "3 Einträge gespeichert" in s
    s = fahrten_posten(mit_micra, km_anfang=["1150", "1170"], km_ende=["1160", "1200"], m1=["Anna", "Ben"])
    assert "nichts gespeichert" in s and "fehlen 10 km" in s                    # Lücke zwischen zwei neuen Zeilen
    assert db(mit_micra).execute("SELECT COUNT(*) FROM fahrten").fetchone()[0] == 3


def test_beliebig_viele_fuer_wen_spalten(mit_micra):
    d = db(mit_micra)
    for n in ("Dora", "Emil", "Fritz", "Gabi"):
        dbm.person_anlegen(d, n, Fraction(0))
    namen = ["Anna", "Ben", "Carla", "Dora", "Emil", "Fritz", "Gabi"]
    s = fahrten_posten(mit_micra, km_ende=["1070"], **{f"m{i + 1}": [n] for i, n in enumerate(namen)})
    assert "1 Einträge gespeichert" in s
    fz, fahrten, *_ = dbm.auto_daten(db(mit_micra), "Micra")
    assert fahrten[0].mitfahrer == namen
    assert auto.km_pro_nutzer(fz, fahrten, None, None) == {n: 10 for n in namen}             # 70 km / 7
    s = seite(mit_micra.get("/auto/Micra"))
    assert s.count("Für wen ") >= 5


def test_fuer_wen_doppelt_abgelehnt(mit_micra):
    s = fahrten_posten(mit_micra, km_ende=["1070"], m1=["Anna"], m2=["Anna"])
    assert "steht jemand doppelt" in s


# ----------------------------------------------------------------------------- Personen umbenennen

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


# ----------------------------------------------------------------------------- Kontobuch / Abhakliste

def test_kontobuch_konten_uebertraege_und_abgleich(c):
    """Start: 129,50 € gesamt, davon 100 € Spendentopf auf dem Unterkonto. Eine Spende (20 €) landet im
    Hauptkonto; erst der Übertrag bringt sie aufs Unterkonto."""
    spendeneinnahme(c, datum=["5"], betrag=["20"])
    assert dbm.unterkonto_abgleich(db(c)) == (120, 100)                  # Soll 120, Ist 100
    s = seite(c.get("/kontobuch?konto=spenden"))
    assert "Noch <b>20,00 €</b> vom Hauptkonto aufs Spenden-Unterkonto" in s
    assert "Noch <b>20,00 €</b> aufs Spenden-Unterkonto übertragen" in seite(c.get("/"))
    s = seite(c.post("/kontobuch/uebertrag", data={"datum": "2027-01-06", "betrag": "20", "richtung": "hin",
                                                    "notiz": "Spenden Januar"}, follow_redirects=True))
    assert "Übertrag eingetragen" in s
    assert dbm.unterkonto_abgleich(db(c)) == (120, 120)
    haupt = dbm.kontobuch(db(c), "haupt")
    spenden = dbm.kontobuch(db(c), "spenden")
    assert haupt[0] == euro("29,50") and [z["betrag"] for z in haupt[1]] == [20, -20]
    assert spenden[0] == 100 and [z["betrag"] for z in spenden[1]] == [20] and spenden[1][-1]["saldo"] == 120
    beide = dbm.kontobuch(db(c))                                         # zusammen: Überträge heben sich auf
    assert [z["art"] for z in beide[1]] == ["Spende"] and beide[1][-1]["saldo"] == euro("149,50")
    assert kontrolle(dbm.laden(db(c))) == euro("149,50")                 # Kontostände unverändert
    # zurück und löschen
    nr = db(c).execute("SELECT id FROM uebertraege").fetchone()[0]
    seite(c.post(f"/kontobuch/uebertrag/{nr}/loeschen"))
    assert dbm.unterkonto_abgleich(db(c)) == (120, 100)


def test_abhakliste_und_haken_verfaellt_bei_aenderung(c):
    geldeingang(c, datum=["3", "4"], von=["Ben", "Anna"], betrag=["63", "10"])
    assert dbm.offene_haken(db(c), "2027-01") == 2
    nr = db(c).execute("SELECT id FROM zahlungen WHERE person = 'Ben'").fetchone()[0]
    antwort = c.post("/kontobuch/haken", data={"konto": "haupt", "tabelle": "zahlungen", "nr": nr, "an": "1"})
    assert antwort.get_json() == {"ok": True}
    assert dbm.offene_haken(db(c), "2027-01") == 1
    assert "<b>1</b> Buchung(en) in 2027-01" in seite(c.get("/"))
    # Betrag geändert -> Haken weg
    seite(c.post(f"/aendern/geldeingaenge/{nr}", data={"monat": "2027-01", "tabelle": "zahlungen", "datum": "3",
                                                       "von": "Ben", "betrag": "65", "kategorie": "",
                                                       "notiz": ""}))
    assert dbm.offene_haken(db(c), "2027-01") == 2
    # Haken wieder entfernen geht auch
    c.post("/kontobuch/haken", data={"konto": "haupt", "tabelle": "zahlungen", "nr": nr, "an": "1"})
    c.post("/kontobuch/haken", data={"konto": "haupt", "tabelle": "zahlungen", "nr": nr, "an": "0"})
    assert dbm.offene_haken(db(c), "2027-01") == 2
    # unbekannte Zeile
    antwort = c.post("/kontobuch/haken", data={"konto": "haupt", "tabelle": "zahlungen", "nr": 999, "an": "1"})
    assert antwort.status_code == 409


def test_kontobuch_monatsfilter_startet_mit_saldo_vormonat(c):
    geldeingang(c, datum=["3"], von=["Ben"], betrag=["63"])
    dbm.monat_abschliessen(db(c), "2027-01")
    geldeingang(c, "2027-02", datum=["3"], von=["Ben"], betrag=["7"])
    start, zeilen = dbm.kontobuch(db(c), "haupt", "2027-02")
    assert start == euro("92,50") and [z["betrag"] for z in zeilen] == [7] and zeilen[0]["saldo"] == euro("99,50")
    s = seite(c.get("/kontobuch"))                                       # Standard: offener Monat (2027-02)
    assert "Saldo Ende Vormonat" in s and "0 von 1 abgehakt" in s.replace("<b id=\"anzahl-abgehakt\">", "").replace("</b>", "")


def test_uebertrag_falsch(c):
    vorher = schnappschuss(c)
    for daten, meldung in [({"datum": "", "betrag": "5"}, "Datum"), ({"datum": "2027-01-06", "betrag": "-5"}, "ohne Minus"),
                           ({"datum": "2027-01-06", "betrag": "0"}, "ohne Minus")]:
        s = seite(c.post("/kontobuch/uebertrag", data={"richtung": "hin", **daten}, follow_redirects=True))
        assert "Nicht gespeichert" in s and meldung in s
    dbm.monat_abschliessen(db(c), "2027-01")
    s = seite(c.post("/kontobuch/uebertrag", data={"datum": "2027-01-06", "betrag": "5", "richtung": "hin"},
                     follow_redirects=True))
    assert "abgeschlossen" in s
    assert db(c).execute("SELECT COUNT(*) FROM uebertraege").fetchone()[0] == 0
    assert {k: v for k, v in schnappschuss(c).items() if k != "monatsabschluesse"} == \
           {k: v for k, v in vorher.items() if k != "monatsabschluesse"}


def test_fahrzeug_kategorie_nicht_in_den_auswahllisten(mit_micra):
    for pfad in ["/eintragen/ausgaben", "/eintragen/geldeingaenge"]:
        s = seite(mit_micra.get(pfad))
        assert "Auto (Micra)" not in s, pfad
        assert "Hausprojekt" in s, pfad
    # Anteile: nicht in der Anteile-Tabelle (nur unten in der Kategorien-Liste, mit Vermerk „Fahrzeug“)
    tabelle = seite(mit_micra.get("/anteile")).split('id="kategorien"')[0]
    assert "Auto (Micra)" not in tabelle and "Hausprojekt" in tabelle
    # Spendenausgaben (seit v2.2): Auto-Kategorie wählbar, in einer eigenen Gruppe „Autos“
    s = seite(mit_micra.get("/eintragen/spendenausgaben"))
    assert '<optgroup label="Autos"><option>Auto (Micra)</option>' in s


@pytest.mark.parametrize("art, daten", [
    ("ausgaben", {"wer": ["Anna"], "kategorie": ["Auto (Micra)"]}),
    ("geldeingaenge", {"datum": ["3"], "von": ["GmbH"], "kategorie": ["Auto (Micra)"]}),
])
def test_fahrzeug_kategorie_wird_abgelehnt(mit_micra, art, daten):
    vorher = schnappschuss(mit_micra)
    s = seite(mit_micra.post(f"/eintragen/{art}", data={"monat": "2027-01", "betrag": ["10"], "kommentar": [""],
                                                         **daten}))
    assert "ist die Kategorie des Fahrzeugs Micra" in s and "Fahrzeugseite" in s
    assert schnappschuss(mit_micra) == vorher


def test_spendenausgabe_mit_auto_kategorie(mit_micra):
    """v2.2 (Daniel): Reifen aus Spenden trägt man unter Spendenausgaben ein, mit der Auto-Kategorie.
    Rechnung wie jede Spendenausgabe: Fahrer zahlen nichts, der Spendentopf trägt alles –
    a) Anna hat ausgelegt -> Anna +400, Spendentopf -400; b) direkt vom Spendenkonto -> nur Spendentopf -80.
    Die Autoabrechnung sieht davon nichts (sie verteilt nur, was auf der Fahrzeugseite steht)."""
    c = mit_micra
    vorher = kontostaende(dbm.laden(db(c)))
    for wer, betrag, tag in (("Anna", "400", "3"), ("Spendenkonto (direkt)", "80", "4")):
        s = seite(c.post("/eintragen/spendenausgaben", data={
            "monat": "2027-01", "datum": [tag], "wer": [wer], "kategorie": ["Auto (Micra)"],
            "betrag": [betrag], "kommentar": ["Reifen"]}, follow_redirects=True))
        assert "1 Spendenausgaben gespeichert" in s
    nachher = kontostaende(dbm.laden(db(c)))
    differenz = {k: nachher[k] - vorher[k] for k in nachher if nachher[k] != vorher[k]}
    assert differenz == {"Anna": euro("400"), "Spendentopf": euro("-480")}
    s = seite(c.get("/eintragen/spendenausgaben"))
    assert s.count("Auto (Micra)") >= 2                                     # in der Liste der gespeicherten
    stat = bericht.ausgaben_je_kategorie(dbm.laden(db(c)), ["2027-01"])
    assert stat["Auto (Micra)"]["2027-01"] == euro("480")                   # zählt in der Statistik zum Auto
    # Fahrtenbuch + Abrechnung des Micra: die Reifen tauchen dort nicht auf
    dbm.fahrt_eintragen(db(c), "Micra", Fahrt(date(2027, 1, 1), 1100, ["Ben"]))
    e = dbm.auto_vorschau(db(c), "Micra", "2027-01", "2027-03")
    assert e.ausgaben == [] and e.kostenpool == 0


def test_anteile_fuer_fahrzeug_kategorie_abgelehnt(mit_micra):
    with pytest.raises(Fehler, match="Kategorie des Fahrzeugs"):
        dbm.anteil_setzen(db(mit_micra), "Anna", "Auto (Micra)", 100, "2027-01")


# ----------------------------------------------------------------------------- Sperren

def test_abgeschlossener_monat_ist_auf_allen_wegen_gesperrt(c):
    ausgabe(c)
    nr = db(c).execute("SELECT id FROM ausgaben").fetchone()["id"]
    seite(c.post("/abschliessen", data={"monat": "2027-01"}))
    vorher = schnappschuss(c)
    # neu eintragen (auch per manipuliertem Formular), ändern, löschen, nochmal abschließen
    ausgabe(c, "5")
    seite(c.post(f"/aendern/ausgaben/{nr}", data={"monat": "2027-01", "tabelle": "ausgaben", "wer": "Anna",
                                                  "kategorie": "Einkauf", "betrag": "99", "kommentar": ""}))
    seite(c.post("/loeschen", data={"tabelle": "ausgaben", "nr": nr}))
    seite(c.post("/abschliessen", data={"monat": "2027-01"}))
    seite(c.post("/anteile", data={"monat": "2027-01", "Anna|Einkauf": "0"}))
    assert schnappschuss(c) == vorher


def test_reihenfolge_der_abschluesse(c):
    s = seite(c.post("/abschliessen", data={"monat": "2027-02"}, follow_redirects=True))
    assert "Als Nächstes kann nur 2027-01" in s
    seite(c.post("/abschliessen", data={"monat": "2027-01"}))
    seite(c.post("/abschliessen", data={"monat": "2027-02"}))
    s = seite(c.post("/wieder-oeffnen", data={"monat": "2027-01", "grund": "x"}, follow_redirects=True))
    assert "Nur der zuletzt abgeschlossene Monat (2027-02)" in s
    s = seite(c.post("/wieder-oeffnen", data={"monat": "2027-02", "grund": " "}, follow_redirects=True))
    assert "bitte einen Grund" in s
    assert dbm.offener_monat(db(c)) == "2027-03"


def test_storno_nur_einmal_und_nicht_im_offenen_monat(c):
    ausgabe(c)
    nr = db(c).execute("SELECT id FROM ausgaben").fetchone()["id"]
    s = seite(c.get(f"/stornieren?tabelle=ausgaben&nr={nr}", follow_redirects=True))
    assert "bitte einfach löschen" in s
    seite(c.post("/abschliessen", data={"monat": "2027-01"}))
    seite(c.post("/stornieren", data={"tabelle": "ausgaben", "nr": nr, "grund": "falsch"}))
    s = seite(c.post("/stornieren", data={"tabelle": "ausgaben", "nr": nr, "grund": "nochmal"}, follow_redirects=True))
    assert "bereits storniert" in s
    s = seite(c.post("/stornieren", data={"tabelle": "ausgaben", "nr": nr + 99, "grund": "x"}, follow_redirects=True))
    assert "gibt es nicht" in s
    assert db(c).execute("SELECT COUNT(*) FROM stornos").fetchone()[0] == 1


def test_storno_zuruecknehmen_im_offenen_monat(c):
    ausgabe(c)
    nr = db(c).execute("SELECT id FROM ausgaben").fetchone()["id"]
    seite(c.post("/abschliessen", data={"monat": "2027-01"}))
    seite(c.post("/stornieren", data={"tabelle": "ausgaben", "nr": nr, "grund": "falsch"}))
    storno = db(c).execute("SELECT id FROM stornos").fetchone()["id"]
    s = seite(c.get("/monat?m=2027-02"))
    assert "Stornos in diesem Monat (1)" in s
    seite(c.post("/loeschen", data={"tabelle": "stornos", "nr": storno}))
    assert kontostaende(dbm.laden(db(c)))["Anna"] == 70


# ----------------------------------------------------------------------------- Personen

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


def test_startsaldo_nach_abschluss_nicht_aenderbar(c):
    seite(c.post("/abschliessen", data={"monat": "2027-01"}))
    s = seite(c.post("/personen", data={"aktion": "startsaldo", "name": "Ben", "startsaldo": "99"},
                     follow_redirects=True))
    assert "nach dem ersten Monatsabschluss nicht mehr" in s
    assert "Startsaldo <input" not in seite(c.get("/personen"))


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


# ----------------------------------------------------------------------------- Anteile, Auszug -> Absturz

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


def test_sicherheitsnetz_zeigt_verstaendliche_seite(c):
    """Falls eine Seite trotzdem einmal nicht rechnen kann (z. B. alte, schon fehlerhafte Datenbank):
    verständliche Seite statt 'Internal Server Error'."""
    ausgabe(c)
    db(c).execute("DELETE FROM anteile WHERE kategorie = 'Einkauf'").connection.commit()   # absichtlich kaputt
    antwort = c.get("/")
    assert antwort.status_code == 409
    s = antwort.get_data(as_text=True)
    assert "kann gerade nicht berechnet werden" in s and "niemand einen Anteil" in s


# ----------------------------------------------------------------------------- Auto

def _micra(c):
    d = db(c)
    dbm.fahrzeug_anlegen(d, Fahrzeug("Micra", "Auto (Micra)", 1000))
    dbm.fahrt_eintragen(d, "Micra", Fahrt(date(2027, 1, 1), 1100, ["Anna"]))
    dbm.tankung_eintragen(d, "Micra", Tankung(date(2027, 1, 1), euro("50"), "Ben"))
    return d


def test_autobuchungen_nicht_einzeln_aenderbar(c):
    d = _micra(c)
    dbm.auto_abrechnen(d, "Micra", "2027-01", "2027-01")
    nr = d.execute("SELECT id FROM ausgaben").fetchone()["id"]
    vorher = schnappschuss(c)
    s = seite(c.post("/loeschen", data={"tabelle": "ausgaben", "nr": nr}, follow_redirects=True))
    assert "ganze Autoabrechnung aufheben" in s
    seite(c.post(f"/aendern/ausgaben/{nr}", data={"monat": "2027-01", "tabelle": "ausgaben", "wer": "Ben",
                                                  "kategorie": "Einkauf", "betrag": "1", "kommentar": ""}))
    seite(c.post("/abschliessen", data={"monat": "2027-01"}))
    vorher["monatsabschluesse"] = schnappschuss(c)["monatsabschluesse"]
    s = seite(c.post("/stornieren", data={"tabelle": "ausgaben", "nr": nr, "grund": "x"}, follow_redirects=True))
    assert "nicht einzeln storniert" in s
    assert schnappschuss(c) == vorher


def test_auto_aufheben_nur_mit_grund_und_offenem_monat(c):
    d = _micra(c)
    dbm.auto_abrechnen(d, "Micra", "2027-01", "2027-01")
    s = seite(c.post("/auto/Micra/aufheben", data={"grund": ""}, follow_redirects=True))
    assert "Bitte einen Grund" in s
    seite(c.post("/abschliessen", data={"monat": "2027-01"}))
    s = seite(c.post("/auto/Micra/aufheben", data={"grund": "x"}, follow_redirects=True))
    assert "bereits abgeschlossen" in s
    assert db(c).execute("SELECT COUNT(*) FROM auto_abrechnungen").fetchone()[0] == 1


def test_auto_zeitraum_muss_lueckenlos_sein(c):
    d = _micra(c)
    dbm.auto_abrechnen(d, "Micra", "2027-01", "2027-01")
    s = seite(c.post("/auto/Micra/abrechnen", data={"von": "2027-03", "bis": "2027-03"}, follow_redirects=True))
    assert "muss am 2027-02 beginnen" in s
    s = seite(c.post("/auto/Micra/abrechnen", data={"von": "2027-02", "bis": "2027-01"}, follow_redirects=True))
    assert "meldung fehler" in s
    assert db(c).execute("SELECT COUNT(*) FROM auto_abrechnungen").fetchone()[0] == 1


def test_auto_daten_im_abgerechneten_zeitraum_gesperrt(c):
    d = _micra(c)
    dbm.auto_abrechnen(d, "Micra", "2027-01", "2027-03")
    vorher = schnappschuss(c)
    for teil, felder in [("fahrten", {"km_ende": ["1200"], "m1": ["Anna"], "m2": [""], "m3": [""], "m4": [""]}),
                         ("tankungen", {"bezahlt_von": ["Ben"], "betrag": ["5"], "kommentar": [""]})]:
        s = seite(c.post("/auto/Micra", data={"teil": teil, "eintragsmonat": "2027-02", **felder}))
        assert "bereits abgerechnet" in s, teil
    nr = d.execute("SELECT id FROM fahrten").fetchone()["id"]
    seite(c.post("/auto/Micra/loeschen", data={"tabelle": "fahrten", "nr": nr}))
    assert schnappschuss(c) == vorher


def test_unbekanntes_fahrzeug_und_unbekannte_seiten(c):
    assert "/auto" in c.get("/auto/Gibtsnicht").headers["Location"]
    assert c.get("/eintragen/gibtsnicht").status_code == 302
    assert c.get("/gibtsnicht").status_code == 404


# ----------------------------------------------------------------------------- Gesamtszenario

def pruefe_alles(c, abgeschlossen: dict):
    """Die Kontrollen, die IMMER gelten müssen:
    - Summe aller Konten = erwarteter Revolut-Stand (exakt)
    - Stände am Ende abgeschlossener Monate ändern sich nie mehr
    - Alle Seiten öffnen ohne Absturz"""
    buch = dbm.laden(db(c))
    kontrolle(buch)
    for monat, staende in abgeschlossen.items():
        assert kontostaende(buch, monat) == staende, f"Stand Ende {monat} hat sich verändert"
    for pfad in ["/", "/monat", "/personen", "/statistik", "/kontobuch", "/protokoll", "/auto", "/anteile",
                 "/eintragen/ausgaben", "/eintragen/geldeingaenge"]:
        assert c.get(pfad).status_code == 200, pfad
    for m in list(abgeschlossen):
        assert c.get(f"/monat?m={m}").status_code == 200
        assert c.get(f"/monat/export?m={m}&details=on&personen=on&statistik=on").status_code == 200


def test_vier_monate_mit_allem(c):
    """Ein ganzes Jahresviertel wie im echten Leben, nach jedem Schritt alle Kontrollen."""
    d = db(c)
    abgeschlossen = {}

    def abschluss(monat):
        assert "ist abgeschlossen" in seite(c.post("/abschliessen", data={"monat": monat}, follow_redirects=True))
        abgeschlossen[monat] = kontostaende(dbm.laden(db(c)), monat)
        pruefe_alles(c, abgeschlossen)

    dbm.fahrzeug_anlegen(d, Fahrzeug("Micra", "Auto (Micra)", 1000))
    # Januar: Einkäufe, aus Spenden erstattet, Zahlungen, Spende, Einnahme, Fahrten
    ausgabe(c, "90")
    ausgabe(c, "33,33", wer="Ben", kategorie="Hausprojekt")
    ausgabe(c, "10", wer="Carla", kategorie="", aus_spenden="ja")
    geldeingang(c, datum=["3", "4", "6"], von=["Ben", "Carla", "GmbH"], betrag=["40", "60", "20"],
                kategorie=["", "", "Hausprojekt"])
    spendeneinnahme(c, datum=["5"], betrag=["12"], zweck=["Gäste"])
    seite(c.post("/auto/Micra", data={"teil": "fahrten", "eintragsmonat": "2027-01",
                                      "km_ende": ["1030", "1090"], "m1": ["Anna", "Ben"], "m2": ["", "Hausprojekt"],
                                      "m3": ["", ""], "m4": ["", ""]}))
    pruefe_alles(c, abgeschlossen)
    abschluss("2027-01")
    # Februar: Anteile ändern (Carla 50), Fehler korrigieren per Storno, Tanken
    alle = {f"{p}|{k}": "100" for p in ["Anna", "Ben", "Carla"] for k in ["Einkauf", "Hausprojekt", "Auto (Micra)"]}
    seite(c.post("/anteile", data={"monat": "2027-02", **alle, "Carla|Einkauf": "50"}))
    nr = db(c).execute("SELECT id FROM zahlungen WHERE person = 'Carla'").fetchone()["id"]
    seite(c.post("/stornieren", data={"tabelle": "zahlungen", "nr": nr, "grund": "war 70"}))
    geldeingang(c, "2027-02", datum=["2"], von=["Carla"], betrag=["70"], notiz=["Korrektur"])
    ausgabe(c, "45", wer="Carla", monat="2027-02")
    seite(c.post("/auto/Micra", data={"teil": "tankungen", "eintragsmonat": "2027-02", "bezahlt_von": ["Anna"],
                                      "betrag": ["40"], "kommentar": [""]}))
    seite(c.post("/auto/Micra", data={"teil": "fixkosten", "bezeichnung": ["Versicherung"], "betrag": ["240"],
                                      "bezahlt_von": ["Ben"], "gueltig_von": ["2027-01"], "gueltig_bis": ["2027-12"]}))
    abschluss("2027-02")
    # März: Ben zieht aus, Quartals-Autoabrechnung, Wiederöffnen und erneut abschließen
    seite(c.post("/personen", data={"aktion": "auszug", "name": "Ben", "monat": "2027-03"}))
    ausgabe(c, "60", monat="2027-03")
    s = seite(c.post("/auto/abrechnen", data={"von": "2027-01", "bis": "2027-03"}, follow_redirects=True))
    import re
    assert "Alle Fahrzeuge für 2027-01 bis 2027-03 abgerechnet" in s, re.findall(r'class="meldung [^"]*">([^<]*)', s)
    abschluss("2027-03")
    seite(c.post("/wieder-oeffnen", data={"monat": "2027-03", "grund": "Beleg nachgereicht"}))
    del abgeschlossen["2027-03"]
    ausgabe(c, "6", monat="2027-03")
    abschluss("2027-03")
    # April: Ben gleicht aus und wird endabgerechnet; Rest unter 1 Cent geht an den Spendentopf
    ben = kontostaende(dbm.laden(db(c)))["Ben"]
    zahlbetrag = -Fraction(round(ben * 100), 100)
    dbm.zahlung_eintragen(db(c), Zahlung("Ben", date(2027, 4, 1), zahlbetrag))
    s = seite(c.post("/personen", data={"aktion": "endabrechnung", "name": "Ben"}, follow_redirects=True))
    import re
    assert "Ben ist endabgerechnet" in s, re.findall(r'class="meldung [^"]*">([^<]*)', s)
    assert kontostaende(dbm.laden(db(c)))["Ben"] == 0
    ausgabe(c, "17", monat="2027-04")                                  # Ben trägt nichts mehr
    abschluss("2027-04")
    assert kontostaende(dbm.laden(db(c)))["Ben"] == 0
