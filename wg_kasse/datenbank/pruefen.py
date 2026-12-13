"""
pruefen.py – Prüfungen, die mehrere Bereiche brauchen: Gibt es die Person/Kategorie? Ist ihr Konto noch
offen? Stimmt die Rechnung nach einer Änderung noch (Probe)? Wird eine Kategorie sauber umbenannt?
"""

import json
import sqlite3

from wg_kasse.logik import (
    alle_posten, DIREKT_VOM_KONTO, Fehler, Kassenbuch, kontostaende, OHNE_KATEGORIE, SPENDENTOPF,
)


def _person(db, name: str) -> sqlite3.Row:
    zeile = db.execute("SELECT * FROM personen WHERE name = ?", (name,)).fetchone()
    if zeile is None:
        raise Fehler(f"Unbekannte Person '{name}'.")
    return zeile


def _pruefe_konto_offen(db, *namen: str):
    """Auf ein geschlossenes (endabgerechnetes) Konto darf nichts mehr gebucht werden."""
    for name in namen:
        zeile = db.execute("SELECT endabgerechnet FROM personen WHERE name = ?", (name,)).fetchone()
        if zeile is not None and zeile["endabgerechnet"] is not None:
            raise Fehler(f"Das Konto von {name} ist seit {zeile['endabgerechnet']} geschlossen.")


def _probe_verteilung(vorher: Kassenbuch, nachher: Kassenbuch, was: str):
    """SICHERUNG: Rechnet nach einer Änderung an Anteilen oder Personen alles probeweise durch.
    Kann danach eine schon eingetragene Buchung nicht mehr verteilt werden (z. B. niemand trägt
    mehr eine Kategorie), wird die Änderung abgelehnt – sonst könnten Seiten nicht mehr rechnen."""
    try:
        alle_posten(nachher)
        _pruefe_geschlossene_konten(vorher, nachher)
    except Fehler as f:
        raise Fehler(f"{was} wurde nicht gespeichert, weil eine schon eingetragene Buchung dann nicht mehr "
                     f"verteilt werden könnte: {f} Bitte zuerst die Anteile anpassen oder die Buchung ändern.") from None


def _kategorie_name_frei_pruefen(db, neu: str):
    """Darf eine Kategorie so heißen? (erlaubter Name, weder Kategorie noch Person gibt es schon)"""
    if not neu or neu in (SPENDENTOPF, DIREKT_VOM_KONTO, OHNE_KATEGORIE):
        raise Fehler(f"'{neu}' ist als Name nicht erlaubt.")
    if db.execute("SELECT 1 FROM kategorien WHERE name = ?", (neu,)).fetchone():
        raise Fehler(f"Die Kategorie '{neu}' gibt es schon.")
    if db.execute("SELECT 1 FROM personen WHERE name = ?", (neu,)).fetchone():
        raise Fehler(f"'{neu}' ist schon der Name einer Person – Personen und Kategorien brauchen verschiedene "
                     f"Namen (z. B. bei „Für wen“ im Fahrtenbuch).")


def _kategorie_namen_ersetzen(db, alt: str, neu: str):
    """Ersetzt den Kategorie-Namen an allen Stellen. Nur innerhalb von 'with schreiben(db)' aufrufen.
    Die REFERENCES-Regeln werden erst beim Speichern geprüft – so kann der Name an allen
    Stellen nacheinander geändert werden. Die Kategorie behält ihren Platz in der Reihenfolge."""
    db.execute("PRAGMA defer_foreign_keys = ON")
    db.execute("UPDATE kategorien SET name = ? WHERE name = ?", (neu, alt))
    for tabelle in ("anteile", "ausgaben", "einnahmen", "spenden", "fahrzeuge"):
        db.execute(f"UPDATE {tabelle} SET kategorie = ? WHERE kategorie = ?", (neu, alt))
    for tabelle in ("ausgaben", "einnahmen", "sonstige_fahrzeugkosten"):
        for z in db.execute(f"SELECT id, teile FROM {tabelle}").fetchall():
            teile = json.loads(z["teile"])
            if any(teil.get("kategorie") == alt for teil in teile):
                for teil in teile:
                    if teil.get("kategorie") == alt:
                        teil["kategorie"] = neu
                db.execute(f"UPDATE {tabelle} SET teile = ? WHERE id = ?",
                           (json.dumps(teile, ensure_ascii=False), z["id"]))
    for z in db.execute("SELECT id, mitfahrer FROM fahrten").fetchall():
        liste = json.loads(z["mitfahrer"])
        if alt in liste:
            db.execute("UPDATE fahrten SET mitfahrer = ? WHERE id = ?",
                       (json.dumps([neu if m == alt else m for m in liste], ensure_ascii=False), z["id"]))


def _keine_fahrzeug_kategorie(db, name: str):
    zeile = db.execute("SELECT name FROM fahrzeuge WHERE kategorie = ?", (name,)).fetchone()
    if zeile:
        raise Fehler(f"„{name}“ ist die Kategorie des Fahrzeugs {zeile['name']}. Kosten fürs Auto bitte auf der "
                     f"Fahrzeugseite eintragen (Tanken / Fixkosten / Sonstige Kosten) – sie werden dann nach "
                     f"Fahrtenbuch abgerechnet.")


def _kategorie_pruefen(db, name: str):
    zeile = db.execute("SELECT aktiv FROM kategorien WHERE name = ?", (name,)).fetchone()
    if zeile is None:
        raise Fehler(f"Unbekannte Kategorie '{name}'.")
    if not zeile["aktiv"]:
        raise Fehler(f"Die Kategorie '{name}' ist inaktiv.")


def _pruefe_geschlossene_konten(vorher: Kassenbuch, nachher: Kassenbuch):
    """SICHERUNG: Ein neuer Eintrag darf kein geschlossenes Konto verändern."""
    geschlossen = [p.name for p in vorher.personen if p.endabgerechnet is not None]
    if not geschlossen:
        return
    alt, neu = kontostaende(vorher), kontostaende(nachher)
    for name in geschlossen:
        if alt[name] != neu[name]:
            raise Fehler(f"Dieser Eintrag würde das geschlossene Konto von {name} verändern.")
