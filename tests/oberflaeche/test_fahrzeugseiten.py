"""
Menü „Auto“: Fahrzeuge anlegen, bearbeiten und löschen, Fahrtenbuch, Fahrzeug-Kategorien,
Autoabrechnung über die Oberfläche.

Jeder Test hier bedient die Oberfläche wie ein Mensch (über den Flask-Testclient, durch alle Schichten).
Verbotenes muss mit einer verständlichen Meldung abgelehnt werden, und in der Datenbank ändert sich dann nichts.
Gemeinsame Startdaten: conftest.py (Fixture c: Anna, Ben, Carla, Einkauf, Hausprojekt, Januar 2027).
"""

from datetime import date
from fractions import Fraction

import pytest

from wg_kasse import auto, bericht, datenbank as dbm, migrationen
from wg_kasse.auto import Fahrt, Fahrzeug, Tankung
from wg_kasse.logik import euro, Fehler, kontostaende

from tests.oberflaeche.hilfen import db, schnappschuss, seite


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


def test_neues_fahrzeug_fehler_behaelt_eingaben(c):
    s = seite(c.post("/neues-fahrzeug", data={"name": "Bus", "km_start": "abc", "verschleiss": "0,05"}))
    assert "als Zahl" in s and 'value="Bus"' in s and 'value="0,05"' in s
    assert db(c).execute("SELECT COUNT(*) FROM fahrzeuge").fetchone()[0] == 0


def test_neues_fahrzeug_fuehrt_zur_fahrzeugseite(c):
    antwort = c.post("/neues-fahrzeug", data={"name": "Bus", "km_start": "5"})
    assert antwort.headers["Location"].endswith("/auto/Bus")


def fahrzeug_bearbeiten(c, name, **werte):
    """Fahrzeug über „Bearbeiten…“ ändern. Ohne Angabe bleiben die bisherigen Werte (wie im Formular)."""
    z = db(c).execute("SELECT * FROM fahrzeuge WHERE name = ?", (name,)).fetchone()
    daten = {"aktion": "aendern", "neuer_name": name, "km_start": str(z["km_start"]), "halter": z["halter"] or "",
             "verschleiss": "", **werte}
    return seite(c.post(f"/auto/{name}/bearbeiten", data=daten, follow_redirects=True))


def test_fahrzeug_umbenennen_kategorie_wandert_mit(micra_mit_abrechnung):
    c = micra_mit_abrechnung
    vorher = kontostaende(dbm.laden(db(c)))
    s = fahrzeug_bearbeiten(c, "Micra", neuer_name="Flitzer")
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
    s = fahrzeug_bearbeiten(c, "Bus", neuer_name="Kleinbus")
    assert "Kategorie" not in s.split("geändert:")[1].split(".")[0]          # nur der Name in der Meldung
    assert db(c).execute("SELECT kategorie FROM fahrzeuge").fetchone()[0] == "Busse"


def test_kategorie_bleibt_wenn_neue_schon_existiert(mit_micra):
    seite(mit_micra.post("/kategorien", data={"aktion": "kategorien", "kategorien": "Auto (Flitzer)"}))
    s = fahrzeug_bearbeiten(mit_micra, "Micra", neuer_name="Flitzer")
    assert "Kategorie bleibt Auto (Micra)" in s
    assert db(mit_micra).execute("SELECT kategorie FROM fahrzeuge").fetchone()[0] == "Auto (Micra)"


def test_verschleiss_und_halter_gelten_ab_der_naechsten_abrechnung(micra_mit_abrechnung):
    c = micra_mit_abrechnung
    gebucht_vorher = [dict(z) for z in db(c).execute("SELECT * FROM ausgaben")]
    s = fahrzeug_bearbeiten(c, "Micra", halter="Anna", verschleiss="0,05")
    assert "Halter keiner → Anna" in s and "Verschleiß keiner → 0,05 € je km" in s
    assert [dict(z) for z in db(c).execute("SELECT * FROM ausgaben")] == gebucht_vorher   # Januar unverändert
    februar = dbm.auto_vorschau(db(c), "Micra", "2027-02", "2027-02")
    assert februar.verschleiss == euro("5")                                # 100 km × 0,05 €
    # und wieder weg
    s = fahrzeug_bearbeiten(c, "Micra", halter="", verschleiss="")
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
    s = fahrzeug_bearbeiten(c, "Micra", **werte)
    assert meldung in s
    assert schnappschuss(c) == vorher


def test_fahrzeug_name_schon_vergeben(mit_micra):
    seite(mit_micra.post("/neues-fahrzeug", data={"name": "Bus", "km_start": "5"}))
    vorher = schnappschuss(mit_micra)
    assert "gibt es schon" in fahrzeug_bearbeiten(mit_micra, "Micra", neuer_name="Bus")
    assert schnappschuss(mit_micra) == vorher


def test_km_start_nur_ohne_fahrten(mit_micra):
    s = seite(mit_micra.get("/auto/Micra"))
    assert "nicht mehr änderbar" not in s                                  # Eingabefeld statt fester Zahl
    fahrzeug_bearbeiten(mit_micra, "Micra", km_start="1500")
    assert db(mit_micra).execute("SELECT km_start FROM fahrzeuge").fetchone()[0] == 1500
    dbm.fahrt_eintragen(db(mit_micra), "Micra", Fahrt(date(2027, 1, 1), 1600, ["Anna"]))
    assert "nicht mehr änderbar" in seite(mit_micra.get("/auto/Micra"))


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


def test_fahrzeuglisten_neueste_oben(c):
    dbm.fahrzeug_anlegen(db(c), Fahrzeug("Micra", "Auto (Micra)", 1000))
    seite(c.post("/auto/Micra", data={"teil": "tankungen", "eintragsmonat": "2027-01", "bezahlt_von": ["Anna", "Ben"],
                                      "betrag": ["11", "22"], "kommentar": ["erste", "zweite"]}))
    s = seite(c.get("/auto/Micra?teil=tankungen"))
    assert s.index("zweite") < s.index("erste")


def test_fahrzeug_kategorie_nicht_in_den_auswahllisten(mit_micra):
    for pfad in ["/eintragen/ausgaben", "/eintragen/geldeingaenge"]:
        s = seite(mit_micra.get(pfad))
        assert "Auto (Micra)" not in s, pfad
        assert "Hausprojekt" in s, pfad
    # Anteile: nicht in der Anteile-Tabelle (nur unten in der Kategorien-Liste, mit Vermerk „Fahrzeug“)
    tabelle = seite(mit_micra.get("/anteile")).split('id="kategorien"')[0]
    assert "Auto (Micra)" not in tabelle and "Hausprojekt" in tabelle
    # Spendenausgaben: Auto-Kategorie wählbar, in einer eigenen Gruppe „Autos“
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
    """Reifen aus Spenden trägt man unter Spendenausgaben ein, mit der Auto-Kategorie.
    Rechnung wie jede Spendenausgabe: Fahrer zahlen nichts, der Spendentopf trägt alles –
    a) Anna hat ausgelegt -> Anna +400, Spendentopf -400; b) direkt vom Revolut-Konto -> nur Spendentopf -80.
    Die Autoabrechnung sieht davon nichts (sie verteilt nur, was auf der Fahrzeugseite steht)."""
    c = mit_micra
    vorher = kontostaende(dbm.laden(db(c)))
    for wer, betrag, tag in (("Anna", "400", "3"), ("direkt vom Revolut-Konto", "80", "4")):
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


def micra_mit_fahrt(c):
    d = db(c)
    dbm.fahrzeug_anlegen(d, Fahrzeug("Micra", "Auto (Micra)", 1000))
    dbm.fahrt_eintragen(d, "Micra", Fahrt(date(2027, 1, 1), 1100, ["Anna"]))
    dbm.tankung_eintragen(d, "Micra", Tankung(date(2027, 1, 1), euro("50"), "Ben"))
    return d


def test_autobuchungen_nicht_einzeln_aenderbar(c):
    d = micra_mit_fahrt(c)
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
    d = micra_mit_fahrt(c)
    dbm.auto_abrechnen(d, "Micra", "2027-01", "2027-01")
    s = seite(c.post("/auto/Micra/aufheben", data={"grund": ""}, follow_redirects=True))
    assert "Bitte einen Grund" in s
    seite(c.post("/abschliessen", data={"monat": "2027-01"}))
    s = seite(c.post("/auto/Micra/aufheben", data={"grund": "x"}, follow_redirects=True))
    assert "bereits abgeschlossen" in s
    assert db(c).execute("SELECT COUNT(*) FROM auto_abrechnungen").fetchone()[0] == 1


def test_auto_zeitraum_muss_lueckenlos_sein(c):
    d = micra_mit_fahrt(c)
    dbm.auto_abrechnen(d, "Micra", "2027-01", "2027-01")
    s = seite(c.post("/auto/Micra/abrechnen", data={"von": "2027-03", "bis": "2027-03"}, follow_redirects=True))
    assert "muss am 2027-02 beginnen" in s
    s = seite(c.post("/auto/Micra/abrechnen", data={"von": "2027-02", "bis": "2027-01"}, follow_redirects=True))
    assert "meldung fehler" in s
    assert db(c).execute("SELECT COUNT(*) FROM auto_abrechnungen").fetchone()[0] == 1


def test_auto_daten_im_abgerechneten_zeitraum_gesperrt(c):
    d = micra_mit_fahrt(c)
    dbm.auto_abrechnen(d, "Micra", "2027-01", "2027-03")
    vorher = schnappschuss(c)
    for teil, felder in [("fahrten", {"km_ende": ["1200"], "m1": ["Anna"], "m2": [""], "m3": [""], "m4": [""]}),
                         ("tankungen", {"bezahlt_von": ["Ben"], "betrag": ["5"], "kommentar": [""]})]:
        s = seite(c.post("/auto/Micra", data={"teil": teil, "eintragsmonat": "2027-02", **felder}))
        assert "bereits abgerechnet" in s, teil
    nr = d.execute("SELECT id FROM fahrten").fetchone()["id"]
    seite(c.post("/auto/Micra/loeschen", data={"tabelle": "fahrten", "nr": nr}))
    assert schnappschuss(c) == vorher
