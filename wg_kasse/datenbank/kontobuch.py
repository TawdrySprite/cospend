"""
kontobuch.py – Die Bewegungen auf dem Revolut-Konto (wie im Kontoauszug) und die Abhakliste.

Es gibt ein Revolut-Konto. Der Spendentopf ist nur eine Zahl im Programm (wie viel vom Kontostand
Spendengeld ist), kein eigenes Konto. Eine Zeile ist durch (tabelle, nr) eindeutig.
"""

from datetime import date
from fractions import Fraction

from wg_kasse.logik import Fehler
from wg_kasse.monate import monat_von
from wg_kasse.datenbank.basis import einstellung, schreiben, _zeile


def _kontobuch_zeilen(db) -> list[dict]:
    """Alle Bewegungen auf dem Revolut-Konto (ohne Saldo), jede mit tabelle, nr (= Schlüssel fürs Abhaken)."""
    zeilen = []

    def zeile(tabelle, nr, datum, wer, art, betrag, text):
        zeilen.append({"tabelle": tabelle, "nr": nr, "datum": date.fromisoformat(datum),
                       "wer": wer, "art": art, "betrag": Fraction(betrag), "text": text})

    for z in db.execute("SELECT * FROM zahlungen"):
        zeile("zahlungen", z["id"], z["datum"], z["person"], "Zahlung", z["betrag"], z["notiz"])
    for z in db.execute("SELECT * FROM einnahmen"):
        zeile("einnahmen", z["id"], z["datum"], z["von"], "Einnahme", z["betrag"], z["kommentar"])
    for z in db.execute("SELECT * FROM spenden"):
        if Fraction(z["betrag"]) > 0:
            zeile("spenden", z["id"], z["datum"], z["spender"] or "(anonym)", "Spende", z["betrag"], z["zweck"])
        else:
            zeile("spenden", z["id"], z["datum"], "", "Auszahlung aus Spenden", z["betrag"],
                  " · ".join(t for t in (z["zweck"], z["kategorie"]) if t))
    for s in db.execute("SELECT * FROM stornos WHERE tabelle IN ('zahlungen', 'spenden', 'einnahmen')"):
        alt = _zeile(db, s["tabelle"], s["eintrag"])
        wer = alt.get("person") or alt.get("spender") or alt.get("von") or ""
        zeile("stornos", s["id"], s["datum"], wer, "Storno", -Fraction(alt["betrag"]),
              f"Storno vom {date.fromisoformat(alt['datum']):%d.%m.%Y}: {s['grund']}")
    return zeilen


def kontobuch(db, monat: str | None = None) -> tuple[Fraction, list[dict]]:
    """Bewegungen auf dem Revolut-Konto nach Datum, mit Saldo nach jeder Zeile und ob sie abgehakt ist.
    monat: nur dieser Monat; der Startbestand ist dann der Saldo am Ende des Vormonats.
    Rückgabe: (Startbestand, Zeilen)."""
    start = (sum((Fraction(z["startsaldo"]) for z in db.execute("SELECT startsaldo FROM personen")), Fraction(0))
             + Fraction(einstellung(db, "spendentopf_start", "0")))
    zeilen = _kontobuch_zeilen(db)
    zeilen.sort(key=lambda z: z["datum"])                  # stabil: gleiche Tage in Eintragsreihenfolge
    haken = {(h["tabelle"], h["nr"]): (h["datum"], h["betrag"])
             for h in db.execute("SELECT * FROM kontobuch_haken")}
    saldo = start
    for z in zeilen:
        saldo += z["betrag"]
        z["saldo"] = saldo
        z["abgehakt"] = haken.get((z["tabelle"], z["nr"])) == (z["datum"].isoformat(), str(z["betrag"]))
    if monat:
        davor = [z for z in zeilen if monat_von(z["datum"]) < monat]
        start = davor[-1]["saldo"] if davor else start
        zeilen = [z for z in zeilen if monat_von(z["datum"]) == monat]
    return start, zeilen


def haken_setzen(db, tabelle: str, nr: int, abgehakt: bool):
    """Abhakliste im Kontobuch. Gespeichert werden Datum und Betrag der Zeile: Ändern sie sich später,
    ist der Haken weg und die Zeile muss neu verglichen werden."""
    if not abgehakt:
        with schreiben(db):
            db.execute("DELETE FROM kontobuch_haken WHERE tabelle = ? AND nr = ?", (tabelle, nr))
        return
    passend = [z for z in _kontobuch_zeilen(db) if (z["tabelle"], z["nr"]) == (tabelle, nr)]
    if not passend:
        raise Fehler("Diese Zeile gibt es im Kontobuch nicht (mehr).")
    z = passend[0]
    with schreiben(db):
        db.execute("INSERT OR REPLACE INTO kontobuch_haken (tabelle, nr, datum, betrag) VALUES (?, ?, ?, ?)",
                   (tabelle, nr, z["datum"].isoformat(), str(z["betrag"])))


def offene_haken(db, monat: str) -> int:
    """Wie viele Zeilen im Monat noch nicht abgehakt sind."""
    return sum(1 for z in kontobuch(db, monat)[1] if not z["abgehakt"])
