"""
hilfen.py – Kleine Hilfen, die viele Anwendungsfälle brauchen.
"""

from fractions import Fraction
from pathlib import Path

from wg_kasse import bericht, datenbank as dbm
from wg_kasse.logik import AusSpendentopf, Fehler
from wg_kasse.vertrag import FahrzeugDTO


def nur_aus_spendentopf(teile_json: str) -> bool:
    """Trägt der Spendentopf die ganze Ausgabe? (= Haken „aus Spenden erstatten“)"""
    teile = dbm.teile_aus_json(teile_json or "[]")
    return len(teile) == 1 and isinstance(teile[0].verteilung, AusSpendentopf)


def ausgabe_aufteilung(teile_json: str) -> tuple[str, bool]:
    """Wer trägt die Kosten einer Ausgabe? Für die Spalte im Monatsbericht. Ergebnis: (Text, ist Spende)
        keine Teile (Normalfall)    -> „alle nach Anteilen“   (Schlüssel der Kategorie)
        100 % Spendentopf           -> „Spende – Spendentopf erstattet“   (dieselbe Prüfung wie die
                                        Listen unter „Eintragen“: nur_aus_spendentopf)
        sonst (z. B. Autoabrechnung) -> Kurzbeschreibung wie in Excel/PDF, z. B. „50 € nach km“"""
    if nur_aus_spendentopf(teile_json):
        return "Spende – Spendentopf erstattet", True
    teile = dbm.teile_aus_json(teile_json or "[]")
    return (bericht.teile_kurz(teile) if teile else "alle nach Anteilen"), False


def verbindung(db_pfad: str):
    """Datenbank öffnen (und das Schema bei Bedarf aktualisieren). Die API holt sich die Verbindung hier –
    sie kennt datenbank/ nicht."""
    return dbm.oeffnen(db_pfad)


def eingerichtet(db) -> bool:
    return dbm.einstellung(db, "startmonat") is not None


def _eingerichtet_pruefen(db):
    if not eingerichtet(db):
        raise Fehler("Die Kasse ist noch nicht eingerichtet (Startmonat fehlt).")


def offene_personen(db) -> list[str]:
    return [p.name for p in dbm.laden(db).personen if p.endabgerechnet is None]


def alle_personen(db) -> list[str]:
    return [p.name for p in dbm.laden(db).personen]


def verteil_kategorien(db) -> list[str]:
    """Kategorien für Ausgaben, Einnahmen und Anteile – ohne die Fahrzeug-Kategorien
    (die sind nur das Etikett der Autoabrechnung)."""
    fahrzeug = dbm.fahrzeug_kategorien_liste(db)
    return [k for k in dbm.aktive_kategorien(db) if k not in fahrzeug]


def fahrzeug_namen(db) -> list[str]:
    return [z["name"] for z in db.execute("SELECT name FROM fahrzeuge ORDER BY rowid")]


def sicherungsordner(db_pfad: str) -> str:
    return str(Path(db_pfad).parent / "sicherungen")


def _text(v) -> str:
    return "" if v is None else str(v)


def _belegte(zeilen: list[dict]) -> list[int]:
    return [i for i, z in enumerate(zeilen) if any(str(v or "").strip() for v in z.values())]


def _fahrzeug_dto(z, loeschbar=False) -> FahrzeugDTO:
    return FahrzeugDTO(z["name"], z["kategorie"], z["km_start"], z["halter"],
                       Fraction(z["verschleiss_pro_km"]) if z["verschleiss_pro_km"] else None, loeschbar)


XLSX = "application/vnd.openxmlformats-officedocument.spreadsheetml.sheet"
