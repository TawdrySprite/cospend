"""
sicherung.py – Eine Sicherungskopie der ganzen Datenbank anlegen.

Gebraucht von der Datensicherung (Menü „Backup“, nach jedem Monatsabschluss) und von den Migrationen
(vor jedem Programm-Update). Die Kopie heißt wg_kasse_<Datum>_<Uhrzeit>_<Anlass>.db.
"""

import sqlite3
from datetime import datetime
from pathlib import Path


def sicherung_erstellen(db, ordner: str | Path, anlass: str = "") -> str:
    """Kopiert die ganze Datenbank in eine neue Datei mit Datum und Uhrzeit im Namen.
    Nutzt die Sicherungsfunktion von SQLite, die auch bei geöffnetem Programm eine saubere Kopie macht."""
    Path(ordner).mkdir(parents=True, exist_ok=True)
    name = f"wg_kasse_{datetime.now():%Y-%m-%d_%H%M%S}{'_' + anlass if anlass else ''}.db"
    ziel_pfad = str(Path(ordner) / name)
    ziel = sqlite3.connect(ziel_pfad)
    try:
        db.backup(ziel)
    finally:
        ziel.close()
    return ziel_pfad
