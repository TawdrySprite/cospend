"""
kategorien.py – Kategorien: anlegen, aktiv/inaktiv, im Fahrtenbuch auswählbar, umbenennen.
"""

from wg_kasse.logik import Fehler, kontostaende, OHNE_KATEGORIE
from wg_kasse.datenbank.basis import _protokoll, schreiben
from wg_kasse.datenbank.laden import laden
from wg_kasse.datenbank.pruefen import _kategorie_name_frei_pruefen, _kategorie_namen_ersetzen
from wg_kasse.datenbank.fahrzeuge import fahrzeug_kategorien_liste


def kategorie_anlegen(db, name: str):
    """Kurzform für eine Kategorie (für Tests und Skripte; die Oberfläche nimmt kategorien_anlegen)."""
    kategorien_anlegen(db, [name])


def kategorien_anlegen(db, namen: list[str]):
    """Legt mehrere Kategorien an – GANZ ODER GAR NICHT (doppelte Namen werden vorher erkannt)."""
    vorhanden = {z["name"] for z in db.execute("SELECT name FROM kategorien")}
    neu = []
    for name in namen:
        name = name.strip()
        if not name:
            raise Fehler("Die Kategorie braucht einen Namen.")
        if name in vorhanden or name in neu:
            raise Fehler(f"Die Kategorie '{name}' gibt es schon – es wurde keine angelegt.")
        neu.append(name)
    with schreiben(db):
        for name in neu:
            db.execute("INSERT INTO kategorien (name, aktiv) VALUES (?, 1)", (name,))
            _protokoll(db, "Kategorie angelegt", name)


def kategorie_aktiv_setzen(db, name: str, aktiv: bool):
    with schreiben(db):
        if db.execute("UPDATE kategorien SET aktiv = ? WHERE name = ?", (int(aktiv), name)).rowcount == 0:
            raise Fehler(f"Unbekannte Kategorie '{name}'.")
        _protokoll(db, "Kategorie aktiv" if aktiv else "Kategorie inaktiv", name)


def kategorie_fahrtenbuch_setzen(db, name: str, auswaehlbar: bool):
    """Haken „im Fahrtenbuch auswählbar“: gilt für alle Fahrzeuge. Schon eingetragene Fahrten bleiben."""
    with schreiben(db):
        if db.execute("UPDATE kategorien SET fahrtenbuch = ? WHERE name = ?", (int(auswaehlbar), name)).rowcount == 0:
            raise Fehler(f"Unbekannte Kategorie '{name}'.")
        _protokoll(db, "Kategorie im Fahrtenbuch" if auswaehlbar else "Kategorie nicht im Fahrtenbuch", name)


def fahrtenbuch_kategorien(db) -> list[str]:
    """Kategorien für „Für wen“ im Fahrtenbuch: aktiv, angehakt und keine Fahrzeug-Kategorie."""
    fahrzeug = fahrzeug_kategorien_liste(db)
    return [z["name"] for z in db.execute("SELECT name FROM kategorien WHERE aktiv = 1 AND fahrtenbuch = 1 "
                                          "AND name != ? ORDER BY rowid", (OHNE_KATEGORIE,)) if z["name"] not in fahrzeug]


def kategorie_umbenennen(db, alt: str, neu: str):
    """Gibt einer Kategorie einen neuen Namen – überall: Anteile, Buchungen, Spenden, Fahrzeuge,
    gespeicherte Teile der Autoabrechnung, Fahrten („Für wen“). Wie beim Umbenennen von Personen:
    Beträge ändern sich nicht (Probe: alle Kontostände genau gleich), das Protokoll bleibt, wie es war."""
    neu = neu.strip()
    if alt == OHNE_KATEGORIE or db.execute("SELECT 1 FROM kategorien WHERE name = ?", (alt,)).fetchone() is None:
        raise Fehler(f"Unbekannte Kategorie '{alt}'.")
    if neu == alt:
        raise Fehler("Der neue Name ist derselbe wie der alte.")
    _kategorie_name_frei_pruefen(db, neu)
    vorher = kontostaende(laden(db))
    with schreiben(db):
        _kategorie_namen_ersetzen(db, alt, neu)
        if kontostaende(laden(db)) != vorher:                    # Probe
            raise Fehler("Beim Umbenennen würden sich Kontostände ändern – es wurde nichts geändert.")
        _protokoll(db, "Kategorie umbenannt", neu, alt={"name": alt}, neu={"name": neu})


def aktive_kategorien(db) -> list[str]:
    return [z["name"] for z in db.execute("SELECT name FROM kategorien WHERE aktiv = 1 AND name != ? ORDER BY rowid",
                                          (OHNE_KATEGORIE,))]
