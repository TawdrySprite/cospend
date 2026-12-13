"""
Hilfen für die Oberflächen-Tests: Datenbank öffnen, Seiten prüfen, Masken ausfüllen.
"""

from wg_kasse import datenbank as dbm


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


def anteile_von(c, person):
    return sorted((z["kategorie"], z["gueltig_ab"], z["wert"])
                  for z in db(c).execute("SELECT * FROM anteile WHERE person = ?", (person,)))
