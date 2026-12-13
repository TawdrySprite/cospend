"""
anteile.py – Anteile je Person und Kategorie (0 = zahlt nichts, 100 = voller Anteil), gültig ab einem Monat.
"""

from wg_kasse.logik import Anteil, Fehler
from wg_kasse.datenbank.basis import offener_monat, _protokoll, pruefe_offen, schreiben
from wg_kasse.datenbank.laden import laden
from wg_kasse.datenbank.pruefen import _keine_fahrzeug_kategorie, _probe_verteilung


def anteil_setzen(db, person: str, kategorie: str, wert: int, gueltig_ab: str):
    """Neuer Anteil ab einem Monat. Gilt nie rückwirkend: der Monat muss offen sein."""
    anteile_setzen(db, [(person, kategorie, wert)], gueltig_ab)


def anteile_setzen(db, aenderungen: list[tuple[str, str, int]], gueltig_ab: str):
    """Mehrere Anteile ab einem Monat setzen – GANZ ODER GAR NICHT.
    aenderungen: [(Person, Kategorie, Wert), …]. Vorher wird probeweise durchgerechnet (siehe
    _probe_verteilung), damit keine schon eingetragene Ausgabe ohne Träger dasteht."""
    pruefe_offen(db, gueltig_ab)
    for _, kategorie, _ in aenderungen:
        _keine_fahrzeug_kategorie(db, kategorie)
    vorher, nachher = laden(db), laden(db)
    for person, kategorie, wert in aenderungen:
        nachher.anteile = [a for a in nachher.anteile
                           if (a.person, a.kategorie, a.gueltig_ab) != (person, kategorie, gueltig_ab)]
        nachher.anteile.append(Anteil(person, kategorie, wert, gueltig_ab))
    _probe_verteilung(vorher, nachher, "Die Änderung der Anteile")
    with schreiben(db):
        for person, kategorie, wert in aenderungen:
            alt = db.execute("SELECT wert FROM anteile WHERE person = ? AND kategorie = ? AND gueltig_ab = ?",
                             (person, kategorie, gueltig_ab)).fetchone()
            db.execute("INSERT OR REPLACE INTO anteile (person, kategorie, wert, gueltig_ab) VALUES (?, ?, ?, ?)", (person, kategorie, wert, gueltig_ab))
            _protokoll(db, "Anteil gesetzt", f"{person} / {kategorie} ab {gueltig_ab}",
                       alt["wert"] if alt else None, wert)


def anteil_loeschen(db, person: str, kategorie: str, gueltig_ab: str):
    """Nimmt eine Anteils-Änderung in einem offenen Monat zurück: dann gilt wieder der Wert davor
    (oder 0, wenn es keinen gab). Mit Probe wie beim Setzen."""
    pruefe_offen(db, gueltig_ab)
    zeile = db.execute("SELECT wert FROM anteile WHERE person = ? AND kategorie = ? AND gueltig_ab = ?",
                       (person, kategorie, gueltig_ab)).fetchone()
    if zeile is None:
        raise Fehler(f"Es gibt keinen Anteil {person} / {kategorie} ab {gueltig_ab}.")
    vorher, nachher = laden(db), laden(db)
    nachher.anteile = [a for a in nachher.anteile if (a.person, a.kategorie, a.gueltig_ab) != (person, kategorie, gueltig_ab)]
    _probe_verteilung(vorher, nachher, "Das Zurücknehmen des Anteils")
    with schreiben(db):
        db.execute("DELETE FROM anteile WHERE person = ? AND kategorie = ? AND gueltig_ab = ?",
                   (person, kategorie, gueltig_ab))
        _protokoll(db, "Anteil zurückgenommen", f"{person} / {kategorie} ab {gueltig_ab}", alt=zeile["wert"])


def anteile_in_offenen_monaten(db) -> list[dict]:
    """Anteils-Einträge, die ab einem offenen Monat gelten (nur die lassen sich zurücknehmen),
    jeweils mit dem Wert, der davor galt."""
    ergebnis = []
    for z in db.execute("SELECT * FROM anteile WHERE gueltig_ab >= ? ORDER BY gueltig_ab DESC, rowid DESC",
                        (offener_monat(db),)):
        davor = db.execute("SELECT wert FROM anteile WHERE person = ? AND kategorie = ? AND gueltig_ab < ? "
                           "ORDER BY gueltig_ab DESC LIMIT 1", (z["person"], z["kategorie"], z["gueltig_ab"])).fetchone()
        ergebnis.append({**dict(z), "davor": davor["wert"] if davor else None})
    return ergebnis
