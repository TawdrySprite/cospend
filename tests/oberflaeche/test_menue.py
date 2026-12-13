"""
Menü, Backup und Fehlerseiten.

Jeder Test hier bedient die Oberfläche wie ein Mensch (über den Flask-Testclient, durch alle Schichten).
Verbotenes muss mit einer verständlichen Meldung abgelehnt werden, und in der Datenbank ändert sich dann nichts.
Gemeinsame Startdaten: conftest.py (Fixture c: Anna, Ben, Carla, Einkauf, Hausprojekt, Januar 2027).
"""

import re
from pathlib import Path

from tests.oberflaeche.hilfen import ausgabe, db, seite


def test_menue_neu_sortiert(c):
    s = seite(c.get("/"))
    oben = s.split("<nav>")[1].split("</nav>")[0]
    titel = re.findall(r'<a href="[^"]*"(?: class="aktiv")?>([^<]+)</a>', oben)
    assert titel == ["Aktueller Monat", "Eintragen", "Auto", "Personen &amp; Anteile", "Kontobuch", "Berichte", "Backup"]
    assert '<nav class="unter">' not in s                                   # einzelner Punkt: keine Unterleiste
    unter = seite(c.get("/statistik")).split('<nav class="unter">')[1].split("</nav>")[0]
    assert re.findall(r">([^<]+)</a>", unter) == ["Monatsberichte", "Zum Teilen", "Statistik", "Protokoll"]
    assert "Einrichtung" not in s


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


def test_backup(c):
    s = seite(c.get("/backup"))
    assert "Sicherung jetzt erstellen" in s and 'class="aktiv">Backup<' in s
    antwort = c.post("/sicherung")
    assert antwort.headers["Location"].endswith("/backup")
    assert list((Path(c.db_pfad).parent / "sicherungen").glob("*.db"))


def test_unbekanntes_fahrzeug_und_unbekannte_seiten(c):
    assert "/auto" in c.get("/auto/Gibtsnicht").headers["Location"]
    assert c.get("/eintragen/gibtsnicht").status_code == 302
    assert c.get("/gibtsnicht").status_code == 404


def test_sicherheitsnetz_zeigt_verstaendliche_seite(c):
    """Falls eine Seite trotzdem einmal nicht rechnen kann (z. B. alte, schon fehlerhafte Datenbank):
    verständliche Seite statt 'Internal Server Error'."""
    ausgabe(c)
    db(c).execute("DELETE FROM anteile WHERE kategorie = 'Einkauf'").connection.commit()   # absichtlich kaputt
    antwort = c.get("/")
    assert antwort.status_code == 409
    s = antwort.get_data(as_text=True)
    assert "kann gerade nicht berechnet werden" in s and "niemand einen Anteil" in s
