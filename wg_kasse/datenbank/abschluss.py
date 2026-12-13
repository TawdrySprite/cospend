"""
abschluss.py – Einen Monat abschließen (danach ist er gesperrt) oder mit Grund wieder öffnen.
"""

from datetime import datetime

from wg_kasse.logik import Fehler, kontrolle
from wg_kasse.anzeige import anzeigen
from wg_kasse.datenbank.basis import letzter_abschluss, offener_monat, _protokoll, schreiben
from wg_kasse.datenbank.laden import laden


def monat_abschliessen(db, monat: str):
    """Schließt den offenen Monat ab – nur wenn die Kontrolle gegen Revolut aufgeht."""
    if monat != offener_monat(db):
        raise Fehler(f"Als Nächstes kann nur {offener_monat(db)} abgeschlossen werden.")
    revolut = kontrolle(laden(db), monat)   # meldet einen Fehler, falls die Rechnung nicht aufgeht
    with schreiben(db):
        db.execute("INSERT INTO monatsabschluesse (monat, abgeschlossen_am) VALUES (?, ?)",
                   (monat, datetime.now().isoformat(timespec="seconds")))
        _protokoll(db, "Monatsabschluss", monat, neu={"revolut_soll": anzeigen(revolut)})


def monat_wieder_oeffnen(db, monat: str, grund: str):
    """Ausnahme: den zuletzt abgeschlossenen Monat wieder öffnen. Ein Grund ist Pflicht."""
    if not grund.strip():
        raise Fehler("Zum Wiederöffnen bitte einen Grund angeben.")
    if monat != letzter_abschluss(db):
        raise Fehler(f"Nur der zuletzt abgeschlossene Monat ({letzter_abschluss(db)}) kann wieder geöffnet werden.")
    with schreiben(db):
        db.execute("DELETE FROM monatsabschluesse WHERE monat = ?", (monat,))
        _protokoll(db, "Monat wieder geöffnet", monat, grund=grund)
