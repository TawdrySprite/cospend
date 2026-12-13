"""
Gesamtszenario: vier Monate mit allem, nach jedem Schritt werden alle Kontrollen geprüft.

Jeder Test hier bedient die Oberfläche wie ein Mensch (über den Flask-Testclient, durch alle Schichten).
Verbotenes muss mit einer verständlichen Meldung abgelehnt werden, und in der Datenbank ändert sich dann nichts.
Gemeinsame Startdaten: conftest.py (Fixture c: Anna, Ben, Carla, Einkauf, Hausprojekt, Januar 2027).
"""

import re
from datetime import date
from fractions import Fraction

from wg_kasse import datenbank as dbm
from wg_kasse.auto import Fahrzeug
from wg_kasse.logik import kontostaende, kontrolle, Zahlung

from tests.oberflaeche.hilfen import ausgabe, db, geldeingang, seite, spendeneinnahme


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
