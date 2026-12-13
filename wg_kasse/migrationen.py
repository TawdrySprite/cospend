"""
migrationen.py – Das Datenbankschema Schritt für Schritt auf den neuesten Stand bringen.

Warum? Jede CoSpend-Version kann das Schema ändern (eine Spalte kommt dazu, eine fällt weg …).
Die Daten einer älteren Version sollen trotzdem weiter funktionieren. Deshalb ist jede Änderung
eine nummerierte MIGRATION. Die Tabelle 'schema_version' merkt sich, welche Nummern in dieser
Datei schon ausgeführt sind. Beim Öffnen passiert:

  1. Fehlende Migrationen werden gesucht (alle Nummern, die noch nicht in schema_version stehen).
  2. Hat die Datei schon Daten, wird VORHER eine Sicherung angelegt
     (daten/sicherungen/wg_kasse_…_vor-programm-update.db).
  3. Die fehlenden Migrationen laufen der Reihe nach, jede GANZ ODER GAR NICHT.
  4. Danach wird geprüft, ob alle Verweise (REFERENCES) noch stimmen.

Stammt die Datei von einer NEUEREN CoSpend-Version (höhere Nummer, als dieses Programm kennt),
wird sie nicht angefasst, sondern mit einer Meldung abgelehnt.

Jede Migration ist so geschrieben, dass sie auch dann nichts kaputt macht, wenn ihre Änderung schon
da ist (z. B. Datenbanken aus Version 1.0/1.1, die noch keine Tabelle schema_version hatten).

Wie man eine neue Migration schreibt: siehe docs/SCHEMA_AENDERN.md.
"""

import sqlite3
from dataclasses import dataclass
from datetime import datetime
from pathlib import Path
from typing import Callable

from wg_kasse.logik import OHNE_KATEGORIE, Fehler


# =============================================================================
# Hilfen, die jede Migration benutzen kann (alle "tolerant": doppelt ausführen schadet nicht)
# =============================================================================

def spalten(db, tabelle: str) -> list[str]:
    """Die Spaltennamen einer Tabelle (leer, wenn es die Tabelle nicht gibt)."""
    return [z[1] for z in db.execute(f"PRAGMA table_info({tabelle})")]


def tabelle_gibt_es(db, tabelle: str) -> bool:
    return db.execute("SELECT 1 FROM sqlite_master WHERE type = 'table' AND name = ?", (tabelle,)).fetchone() is not None


def spalte_hinzufuegen(db, tabelle: str, spalte: str, definition: str):
    """Fügt eine Spalte hinzu, falls es sie noch nicht gibt. Bestehende Zeilen bekommen den
    Vorgabewert aus 'definition' (z. B. "INTEGER NOT NULL DEFAULT 1")."""
    if spalte not in spalten(db, tabelle):
        db.execute(f"ALTER TABLE {tabelle} ADD COLUMN {spalte} {definition}")


def spalte_entfernen(db, tabelle: str, spalte: str):
    """Entfernt eine Spalte, falls es sie gibt. Die Daten der anderen Spalten bleiben.
    Geht das direkt nicht (z. B. weil die Spalte auf eine andere Tabelle verweist), wird die Tabelle
    ohne diese Spalte neu aufgebaut."""
    if spalte not in spalten(db, tabelle):
        return
    try:
        db.execute(f"ALTER TABLE {tabelle} DROP COLUMN {spalte}")
    except sqlite3.OperationalError:
        sql = db.execute("SELECT sql FROM sqlite_master WHERE type = 'table' AND name = ?", (tabelle,)).fetchone()[0]
        kopf, rumpf = sql[:sql.index("(") + 1], sql[sql.index("(") + 1:sql.rindex(")")]
        teile = [t for t in _spaltendefinitionen(rumpf) if t.split()[0].strip('"') != spalte]
        bleiben = [s for s in spalten(db, tabelle) if s != spalte]
        tabelle_neu_aufbauen(db, tabelle, kopf.replace(tabelle, "{tabelle}", 1) + ",".join(teile) + ")", bleiben)


def tabelle_neu_aufbauen(db, tabelle: str, neue_definition: str, uebernehmen: list[str]):
    """Baut eine Tabelle mit neuer Definition auf und übernimmt die Spalten 'uebernehmen'.
    neue_definition: CREATE TABLE {tabelle} (…) – mit dem Platzhalter {tabelle}.
    Die Verweise (REFERENCES) werden erst am Ende der Migration geprüft (defer_foreign_keys)."""
    db.execute("PRAGMA defer_foreign_keys = ON")
    db.execute(neue_definition.format(tabelle=f"{tabelle}_neu"))
    liste = ", ".join(uebernehmen)
    db.execute(f"INSERT INTO {tabelle}_neu ({liste}) SELECT {liste} FROM {tabelle}")
    db.execute(f"DROP TABLE {tabelle}")
    db.execute(f"ALTER TABLE {tabelle}_neu RENAME TO {tabelle}")


def _spaltendefinitionen(rumpf: str) -> list[str]:
    """Zerlegt den Inhalt von CREATE TABLE (…) an den Kommas der obersten Ebene (nicht in Klammern)."""
    teile, tiefe, aktuell = [], 0, ""
    for zeichen in rumpf:
        if zeichen == "(":
            tiefe += 1
        elif zeichen == ")":
            tiefe -= 1
        if zeichen == "," and tiefe == 0:
            teile.append(aktuell)
            aktuell = ""
        else:
            aktuell += zeichen
    teile.append(aktuell)
    return [t for t in teile if t.strip()]


# =============================================================================
# Die Migrationen – NIE eine bestehende ändern, immer eine neue anhängen
# =============================================================================

# So sah das Schema in CoSpend 1.0.0 aus (eingefroren). Neue Spalten/Tabellen kommen als eigene Migration.
SCHEMA_V1 = """
CREATE TABLE IF NOT EXISTS einstellungen (
    schluessel TEXT PRIMARY KEY,
    wert       TEXT NOT NULL
);
CREATE TABLE IF NOT EXISTS personen (
    name       TEXT PRIMARY KEY,
    startsaldo TEXT NOT NULL,
    eingezogen TEXT NOT NULL,
    ausgezogen TEXT,
    endabgerechnet TEXT
);
CREATE TABLE IF NOT EXISTS kategorien (
    name  TEXT PRIMARY KEY,
    aktiv INTEGER NOT NULL DEFAULT 1
);
CREATE TABLE IF NOT EXISTS anteile (
    person     TEXT NOT NULL REFERENCES personen(name),
    kategorie  TEXT NOT NULL REFERENCES kategorien(name),
    wert       INTEGER NOT NULL CHECK (wert BETWEEN 0 AND 100),
    gueltig_ab TEXT NOT NULL,
    PRIMARY KEY (person, kategorie, gueltig_ab)
);
CREATE TABLE IF NOT EXISTS ausgaben (
    id            INTEGER PRIMARY KEY,
    monat         TEXT NOT NULL,
    betrag        TEXT NOT NULL,
    ausgelegt_von TEXT NOT NULL REFERENCES personen(name),
    kategorie     TEXT NOT NULL REFERENCES kategorien(name),
    teile         TEXT NOT NULL,
    kommentar     TEXT NOT NULL DEFAULT ''
);
CREATE TABLE IF NOT EXISTS einnahmen (
    id        INTEGER PRIMARY KEY,
    datum     TEXT NOT NULL,
    betrag    TEXT NOT NULL,
    kategorie TEXT NOT NULL REFERENCES kategorien(name),
    von       TEXT NOT NULL DEFAULT '',
    teile     TEXT NOT NULL,
    kommentar TEXT NOT NULL DEFAULT ''
);
CREATE TABLE IF NOT EXISTS zahlungen (
    id     INTEGER PRIMARY KEY,
    person TEXT NOT NULL REFERENCES personen(name),
    datum  TEXT NOT NULL,
    betrag TEXT NOT NULL,
    notiz  TEXT NOT NULL DEFAULT ''
);
CREATE TABLE IF NOT EXISTS spenden (
    id      INTEGER PRIMARY KEY,
    datum   TEXT NOT NULL,
    betrag  TEXT NOT NULL,
    spender TEXT NOT NULL DEFAULT '',
    zweck   TEXT NOT NULL DEFAULT ''
);
CREATE TABLE IF NOT EXISTS umbuchungen (
    id        INTEGER PRIMARY KEY,
    monat     TEXT NOT NULL,
    von_konto TEXT NOT NULL,
    an_konto  TEXT NOT NULL,
    betrag    TEXT NOT NULL,
    text      TEXT NOT NULL DEFAULT ''
);
CREATE TABLE IF NOT EXISTS stornos (
    id        INTEGER PRIMARY KEY,
    monat     TEXT NOT NULL,
    datum     TEXT NOT NULL,
    tabelle   TEXT NOT NULL,
    eintrag   INTEGER NOT NULL,
    grund     TEXT NOT NULL,
    UNIQUE (tabelle, eintrag)
);
CREATE TABLE IF NOT EXISTS monatsabschluesse (
    monat           TEXT PRIMARY KEY,
    abgeschlossen_am TEXT NOT NULL
);
CREATE TABLE IF NOT EXISTS fahrzeuge (
    name               TEXT PRIMARY KEY,
    kategorie          TEXT NOT NULL REFERENCES kategorien(name),
    km_start           INTEGER NOT NULL,
    halter             TEXT REFERENCES personen(name),
    verschleiss_pro_km TEXT
);
CREATE TABLE IF NOT EXISTS fahrten (
    id        INTEGER PRIMARY KEY,
    fahrzeug  TEXT NOT NULL REFERENCES fahrzeuge(name),
    datum     TEXT NOT NULL,
    km_ende   INTEGER NOT NULL,
    mitfahrer TEXT NOT NULL
);
CREATE TABLE IF NOT EXISTS tankungen (
    id          INTEGER PRIMARY KEY,
    fahrzeug    TEXT NOT NULL REFERENCES fahrzeuge(name),
    datum       TEXT NOT NULL,
    betrag      TEXT NOT NULL,
    bezahlt_von TEXT NOT NULL REFERENCES personen(name),
    kommentar   TEXT NOT NULL DEFAULT ''
);
CREATE TABLE IF NOT EXISTS fixkosten (
    id          INTEGER PRIMARY KEY,
    fahrzeug    TEXT NOT NULL REFERENCES fahrzeuge(name),
    bezeichnung TEXT NOT NULL,
    betrag      TEXT NOT NULL,
    bezahlt_von TEXT NOT NULL REFERENCES personen(name),
    gueltig_von TEXT NOT NULL,
    gueltig_bis TEXT NOT NULL
);
CREATE TABLE IF NOT EXISTS sonstige_fahrzeugkosten (
    id          INTEGER PRIMARY KEY,
    fahrzeug    TEXT NOT NULL REFERENCES fahrzeuge(name),
    datum       TEXT NOT NULL,
    betrag      TEXT NOT NULL,
    bezahlt_von TEXT NOT NULL REFERENCES personen(name),
    bezeichnung TEXT NOT NULL,
    teile       TEXT NOT NULL
);
CREATE TABLE IF NOT EXISTS auto_abrechnungen (
    id         INTEGER PRIMARY KEY,
    fahrzeug   TEXT NOT NULL REFERENCES fahrzeuge(name),
    von        TEXT NOT NULL,
    bis        TEXT NOT NULL,
    ausgaben   TEXT NOT NULL,
    erstellt_am TEXT NOT NULL
);
CREATE TABLE IF NOT EXISTS uebertraege (
    id     INTEGER PRIMARY KEY,
    datum  TEXT NOT NULL,
    betrag TEXT NOT NULL,
    notiz  TEXT NOT NULL DEFAULT ''
);
CREATE TABLE IF NOT EXISTS kontobuch_haken (
    konto   TEXT NOT NULL,
    tabelle TEXT NOT NULL,
    nr      INTEGER NOT NULL,
    datum   TEXT NOT NULL,
    betrag  TEXT NOT NULL,
    PRIMARY KEY (konto, tabelle, nr)
);
CREATE TABLE IF NOT EXISTS protokoll (
    id        INTEGER PRIMARY KEY,
    zeitpunkt TEXT NOT NULL,
    aktion    TEXT NOT NULL,
    was       TEXT NOT NULL,
    alt       TEXT,
    neu       TEXT,
    grund     TEXT NOT NULL DEFAULT ''
);
"""


def _m1_grundschema(db):
    for befehl in SCHEMA_V1.split(";"):          # einzeln, damit alles in derselben Transaktion bleibt
        if befehl.strip():
            db.execute(befehl)


def _m2_spenden_kategorie(db):
    # Spendenausgaben mit Kategorie (für die Statistik); nur bei Auszahlungen (Minus) gefüllt
    spalte_hinzufuegen(db, "spenden", "kategorie", "TEXT REFERENCES kategorien(name)")


def _m3_ohne_kategorie(db):
    # unsichtbarer Platzhalter für „aus Spenden erstatten“ ohne Kategorie (in keiner Auswahl, keiner Statistik)
    db.execute("INSERT OR IGNORE INTO kategorien (name, aktiv) VALUES (?, 1)", (OHNE_KATEGORIE,))


def _m4_fahrtenbuch_haken(db):
    # v1.1: Haken „im Fahrtenbuch auswählbar“ – bestehende Kategorien bleiben auswählbar
    spalte_hinzufuegen(db, "kategorien", "fahrtenbuch", "INTEGER NOT NULL DEFAULT 1")


def _m5_ausgaben_datum(db):
    # v2.1: Spendenausgaben, die einer Person erstattet werden, brauchen den Tag (Pflicht in der Maske).
    # Normale Ausgaben haben weiter nur den Monat -> NULL.
    spalte_hinzufuegen(db, "ausgaben", "datum", "TEXT")


def _m6_kein_unterkonto(db):
    # v2.3: Es gibt nur ein Revolut-Konto, der Spendentopf ist nur eine Zahl. Was nur fürs frühere
    # Spenden-Unterkonto da war, fällt weg: Überträge, deren Haken, der Startbestand des Unterkontos und die
    # Spalte kontobuch_haken.konto (eine Zeile ist schon durch tabelle + nr eindeutig).
    db.execute("DROP TABLE IF EXISTS uebertraege")
    db.execute("DELETE FROM einstellungen WHERE schluessel = 'unterkonto_start'")
    if "konto" in spalten(db, "kontobuch_haken"):
        db.execute("DELETE FROM kontobuch_haken WHERE tabelle = 'uebertraege'")
        tabelle_neu_aufbauen(db, "kontobuch_haken", """CREATE TABLE {tabelle} (
    tabelle TEXT NOT NULL,
    nr      INTEGER NOT NULL,
    datum   TEXT NOT NULL,
    betrag  TEXT NOT NULL,
    PRIMARY KEY (tabelle, nr)
)""", ["tabelle", "nr", "datum", "betrag"])


@dataclass(frozen=True)
class Migration:
    nummer: int
    beschreibung: str
    ausfuehren: Callable


MIGRATIONEN = [
    Migration(1, "Grundschema von CoSpend 1.0.0", _m1_grundschema),
    Migration(2, "spenden.kategorie: Spendenausgaben mit Kategorie", _m2_spenden_kategorie),
    Migration(3, "Platzhalter-Kategorie „(ohne Kategorie)“", _m3_ohne_kategorie),
    Migration(4, "kategorien.fahrtenbuch: Haken „im Fahrtenbuch auswählbar“ (v1.1)", _m4_fahrtenbuch_haken),
    Migration(5, "ausgaben.datum: Tag bei Spendenausgaben (v2.1)", _m5_ausgaben_datum),
    Migration(6, "kein Spenden-Unterkonto mehr: uebertraege, unterkonto_start, kontobuch_haken.konto weg (v2.3)",
              _m6_kein_unterkonto),
]


# =============================================================================
# Ausführen
# =============================================================================

def aktuelle_version() -> int:
    """Die höchste Schema-Nummer, die dieses Programm kennt."""
    return MIGRATIONEN[-1].nummer


def ausgefuehrt(db) -> set[int]:
    if not tabelle_gibt_es(db, "schema_version"):
        return set()
    return {z[0] for z in db.execute("SELECT nummer FROM schema_version")}


def _hat_daten(db) -> bool:
    return tabelle_gibt_es(db, "einstellungen") and db.execute("SELECT COUNT(*) FROM einstellungen").fetchone()[0] > 0


def sichern(db, pfad: str, anlass: str = "vor-programm-update") -> str:
    """Sicherungskopie neben die Datenbank (Ordner 'sicherungen'), mit Datum und Uhrzeit im Namen."""
    ordner = Path(pfad).parent / "sicherungen"
    ordner.mkdir(parents=True, exist_ok=True)
    ziel_pfad = ordner / f"wg_kasse_{datetime.now():%Y-%m-%d_%H%M%S}_{anlass}.db"
    ziel = sqlite3.connect(ziel_pfad)
    try:
        db.backup(ziel)
    finally:
        ziel.close()
    return str(ziel_pfad)


def aktualisieren(db, pfad: str, migrationen: list[Migration] | None = None) -> list[int]:
    """Führt alle fehlenden Migrationen aus (siehe Erklärung oben). Gibt die ausgeführten Nummern zurück."""
    migrationen = MIGRATIONEN if migrationen is None else migrationen
    schon = ausgefuehrt(db)
    bekannt = {m.nummer for m in migrationen}
    if schon - bekannt:
        raise Fehler(f"Diese Datenbank stammt von einer neueren CoSpend-Version (Schema {max(schon)}, dieses "
                     f"Programm kennt nur bis {max(bekannt)}). Bitte die neuere CoSpend-Version benutzen.")
    fehlend = [m for m in sorted(migrationen, key=lambda m: m.nummer) if m.nummer not in schon]
    if not fehlend:
        return []
    if pfad != ":memory:" and _hat_daten(db):
        sichern(db, pfad)                              # Sicherung = genau der alte Stand
    db.commit()
    for m in fehlend:
        # Ganz oder gar nicht: Python startet eine Transaktion nicht von selbst vor CREATE/ALTER,
        # deshalb ausdrücklich BEGIN … COMMIT, bei jedem Fehler ROLLBACK (= alles zurück).
        db.execute("BEGIN")
        try:
            db.execute("CREATE TABLE IF NOT EXISTS schema_version ("
                       "nummer INTEGER PRIMARY KEY, beschreibung TEXT NOT NULL, ausgefuehrt_am TEXT NOT NULL)")
            m.ausfuehren(db)
            db.execute("INSERT INTO schema_version (nummer, beschreibung, ausgefuehrt_am) VALUES (?, ?, ?)",
                       (m.nummer, m.beschreibung, datetime.now().isoformat(timespec="seconds")))
            kaputt = db.execute("PRAGMA foreign_key_check").fetchall()
            if kaputt:
                raise Fehler(f"Migration {m.nummer} ({m.beschreibung}) würde Verweise zerstören "
                             f"({len(kaputt)} Zeilen) – nichts geändert.")
            db.commit()
        except sqlite3.Error as f:
            db.rollback()
            raise Fehler(f"Migration {m.nummer} ({m.beschreibung}) ist fehlgeschlagen: {f}. "
                         f"Die Datenbank ist unverändert, eine Sicherung liegt im Ordner 'sicherungen'.") from None
        except BaseException:
            db.rollback()
            raise
    return [m.nummer for m in fehlend]
