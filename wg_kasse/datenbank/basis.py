"""
basis.py – Grundlagen: Datenbank öffnen, Schreiben in einer Transaktion, Protokoll, Einstellungen,
der offene Monat und die Datensicherung.
"""

import json
import sqlite3
from contextlib import contextmanager
from datetime import datetime
from fractions import Fraction

from wg_kasse import migrationen
from wg_kasse.logik import Fehler
from wg_kasse.monate import naechster_monat
from wg_kasse.sicherung import sicherung_erstellen  # noqa: F401  (dbm.sicherung_erstellen)


EINTRAGS_TABELLEN = ("ausgaben", "einnahmen", "zahlungen", "spenden", "umbuchungen", "stornos")


def oeffnen(pfad: str) -> sqlite3.Connection:
    """Öffnet die Datenbank-Datei (legt sie an, falls es sie noch nicht gibt) und bringt das Schema
    auf den Stand dieses Programms (migrationen.py – vorher automatisch eine Sicherung)."""
    db = sqlite3.connect(pfad)
    db.row_factory = sqlite3.Row            # Zeilen lassen sich dann per Spaltenname lesen
    db.execute("PRAGMA foreign_keys = ON")  # REFERENCES-Regeln wirklich durchsetzen
    try:
        migrationen.aktualisieren(db, pfad)
    except Exception:
        db.close()
        raise
    return db


@contextmanager
def schreiben(db: sqlite3.Connection):
    """Alles in einem 'with schreiben(db):'-Block wird ganz oder gar nicht gespeichert.
    Geht mittendrin etwas schief, bleibt die Datenbank wie vorher."""
    try:
        with db:                            # speichert am Ende, oder macht bei Fehler alles rückgängig
            yield
    except sqlite3.IntegrityError as fehler:
        raise Fehler(f"Ungültige Eingabe (unbekannter Name/Kategorie oder doppelter Eintrag): {fehler}") from None


def _protokoll(db, aktion: str, was: str, alt=None, neu=None, grund: str = ""):
    db.execute("INSERT INTO protokoll (zeitpunkt, aktion, was, alt, neu, grund) VALUES (?, ?, ?, ?, ?, ?)",
               (datetime.now().isoformat(timespec="seconds"), aktion, was,
                json.dumps(alt, ensure_ascii=False) if alt is not None else None,
                json.dumps(neu, ensure_ascii=False) if neu is not None else None,
                grund))


def protokoll(db) -> list[dict]:
    return [dict(z) for z in db.execute("SELECT * FROM protokoll ORDER BY id")]


def einstellung(db, schluessel: str, vorgabe=None):
    zeile = db.execute("SELECT wert FROM einstellungen WHERE schluessel = ?", (schluessel,)).fetchone()
    return zeile["wert"] if zeile else vorgabe


def einrichten(db, startmonat: str, spendentopf_start: Fraction = Fraction(0)):
    """Erster Schritt: ab welchem Monat die Kasse läuft und was im Spendentopf liegt."""
    if letzter_abschluss(db) is not None:
        raise Fehler("Die Startwerte können nach dem ersten Monatsabschluss nicht mehr geändert werden.")
    with schreiben(db):
        for schluessel, wert in (("startmonat", startmonat), ("spendentopf_start", str(Fraction(spendentopf_start)))):
            alt = einstellung(db, schluessel)
            db.execute("INSERT OR REPLACE INTO einstellungen (schluessel, wert) VALUES (?, ?)", (schluessel, wert))
            _protokoll(db, "Einrichtung", schluessel, alt, wert)


def startmonat(db) -> str:
    monat = einstellung(db, "startmonat")
    if monat is None:
        raise Fehler("Die Kasse ist noch nicht eingerichtet (Startmonat fehlt).")
    return monat


def letzter_abschluss(db) -> str | None:
    """Der neueste abgeschlossene Monat, oder None, wenn noch keiner abgeschlossen ist."""
    return db.execute("SELECT MAX(monat) AS m FROM monatsabschluesse").fetchone()["m"]


def offener_monat(db) -> str:
    """Der Monat, der gerade bearbeitet wird (der erste nicht abgeschlossene)."""
    letzter = letzter_abschluss(db)
    return startmonat(db) if letzter is None else naechster_monat(letzter)


def pruefe_offen(db, monat: str):
    """REGEL: In abgeschlossenen Monaten darf nichts mehr geändert werden."""
    if monat < startmonat(db):
        raise Fehler(f"{monat} liegt vor dem Startmonat {startmonat(db)}.")
    letzter = letzter_abschluss(db)
    if letzter is not None and monat <= letzter:
        raise Fehler(f"Der Monat {monat} ist bereits abgeschlossen.")


def _zeile(db, tabelle: str, nr: int) -> dict | None:
    zeile = db.execute(f"SELECT * FROM {tabelle} WHERE id = ?", (nr,)).fetchone()
    return dict(zeile) if zeile else None

