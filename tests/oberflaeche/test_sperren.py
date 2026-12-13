"""
Abgeschlossene Monate: gesperrt auf allen Wegen, Reihenfolge der Abschlüsse, Stornos.

Jeder Test hier bedient die Oberfläche wie ein Mensch (über den Flask-Testclient, durch alle Schichten).
Verbotenes muss mit einer verständlichen Meldung abgelehnt werden, und in der Datenbank ändert sich dann nichts.
Gemeinsame Startdaten: conftest.py (Fixture c: Anna, Ben, Carla, Einkauf, Hausprojekt, Januar 2027).
"""

from wg_kasse import datenbank as dbm
from wg_kasse.logik import kontostaende

from tests.oberflaeche.hilfen import ausgabe, db, schnappschuss, seite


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
