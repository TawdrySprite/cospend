"""
Menü „Kontobuch“: eine Liste für das Revolut-Konto, Abhakliste, Monatsfilter.

Jeder Test hier bedient die Oberfläche wie ein Mensch (über den Flask-Testclient, durch alle Schichten).
Verbotenes muss mit einer verständlichen Meldung abgelehnt werden, und in der Datenbank ändert sich dann nichts.
Gemeinsame Startdaten: conftest.py (Fixture c: Anna, Ben, Carla, Einkauf, Hausprojekt, Januar 2027).
"""

from wg_kasse import datenbank as dbm
from wg_kasse.logik import euro, kontrolle

from tests.oberflaeche.hilfen import db, geldeingang, seite, spendeneinnahme


def test_kontobuch_ein_konto_spendentopf_nur_anzeige(c):
    """Start: 129,50 € auf dem Revolut-Konto, davon 100 € Spendentopf. Es gibt nur ein Konto: eine Spende
    landet einfach darauf, der Spendentopf ist nur der Teil davon, der Spendengeld ist."""
    spendeneinnahme(c, datum=["5"], betrag=["20"])
    start, zeilen = dbm.kontobuch(db(c))
    assert start == euro("129,50") and [(z["art"], z["betrag"]) for z in zeilen] == [("Spende", 20)]
    assert zeilen[-1]["saldo"] == euro("149,50") == kontrolle(dbm.laden(db(c)))
    s = seite(c.get("/kontobuch"))
    soll = s.split('id="soll-stand"')[1].split("</table>")[0]
    assert "149,50 €" in soll and "120,00 €" in soll and "29,50 €" in soll      # gesamt, Spendentopf, übrige Kasse
    for weg in ("Unterkonto", "Hauptkonto", "übertragen", "Übertrag"):            # kein zweites Konto mehr
        assert weg not in s and weg not in seite(c.get("/")), weg
    assert c.post("/kontobuch/uebertrag", data={"datum": "2027-01-06", "betrag": "5"}).status_code == 404


def test_abhakliste_und_haken_verfaellt_bei_aenderung(c):
    geldeingang(c, datum=["3", "4"], von=["Ben", "Anna"], betrag=["63", "10"])
    assert dbm.offene_haken(db(c), "2027-01") == 2
    nr = db(c).execute("SELECT id FROM zahlungen WHERE person = 'Ben'").fetchone()[0]
    antwort = c.post("/kontobuch/haken", data={"tabelle": "zahlungen", "nr": nr, "an": "1"})
    assert antwort.get_json() == {"ok": True}
    assert dbm.offene_haken(db(c), "2027-01") == 1
    assert "<b>1</b> Buchung(en) in 2027-01" in seite(c.get("/"))
    # Betrag geändert -> Haken weg
    seite(c.post(f"/aendern/geldeingaenge/{nr}", data={"monat": "2027-01", "tabelle": "zahlungen", "datum": "3",
                                                       "von": "Ben", "betrag": "65", "kategorie": "",
                                                       "notiz": ""}))
    assert dbm.offene_haken(db(c), "2027-01") == 2
    # Haken wieder entfernen geht auch
    c.post("/kontobuch/haken", data={"tabelle": "zahlungen", "nr": nr, "an": "1"})
    c.post("/kontobuch/haken", data={"tabelle": "zahlungen", "nr": nr, "an": "0"})
    assert dbm.offene_haken(db(c), "2027-01") == 2
    # unbekannte Zeile
    antwort = c.post("/kontobuch/haken", data={"tabelle": "zahlungen", "nr": 999, "an": "1"})
    assert antwort.status_code == 409


def test_kontobuch_monatsfilter_startet_mit_saldo_vormonat(c):
    geldeingang(c, datum=["3"], von=["Ben"], betrag=["63"])
    dbm.monat_abschliessen(db(c), "2027-01")
    geldeingang(c, "2027-02", datum=["3"], von=["Ben"], betrag=["7"])
    start, zeilen = dbm.kontobuch(db(c), "2027-02")
    assert start == euro("192,50") and [z["betrag"] for z in zeilen] == [7] and zeilen[0]["saldo"] == euro("199,50")
    s = seite(c.get("/kontobuch"))                                       # Standard: offener Monat (2027-02)
    assert s.index("+7,00 €") < s.index("Saldo Ende Vormonat")          # neueste oben, Startbestand unten
    assert "Saldo Ende Vormonat" in s and "0 von 1 abgehakt" in s.replace("<b id=\"anzahl-abgehakt\">", "").replace("</b>", "")
