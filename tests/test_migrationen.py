"""
Tests für migrationen.py – das Schema Schritt für Schritt auf den neuesten Stand bringen.

Geprüft wird:
  - eine neue Datei bekommt alle Migrationen, ohne Sicherung (es gibt ja noch nichts zu sichern)
  - Datenbanken aus 1.0 und 1.1 (ohne Tabelle schema_version) werden erkannt und erweitert, mit Sicherung
  - zweites Öffnen ändert nichts und sichert nicht noch einmal
  - eine Datei einer NEUEREN Version wird abgelehnt und nicht angefasst
  - eine fehlerhafte Migration ändert nichts (ganz oder gar nicht)
  - Spalten hinzufügen und entfernen: Daten der übrigen Spalten bleiben erhalten
"""

import sqlite3
from fractions import Fraction

import pytest

from wg_kasse import datenbank as dbm
from wg_kasse import migrationen as mig
from wg_kasse.logik import Fehler, OHNE_KATEGORIE


ALLE = {m.nummer for m in mig.MIGRATIONEN}
N = len(mig.MIGRATIONEN) + 1          # Nummer für eine Test-Migration (die nächste freie)


def roh(pfad):
    d = sqlite3.connect(pfad)
    d.row_factory = sqlite3.Row
    return d


def sicherungen(tmp_path):
    ordner = tmp_path / "sicherungen"
    return sorted(ordner.glob("*.db")) if ordner.exists() else []


def test_neue_datei_bekommt_alle_migrationen_ohne_sicherung(tmp_path):
    d = dbm.oeffnen(str(tmp_path / "neu.db"))
    assert mig.ausgefuehrt(d) == {m.nummer for m in mig.MIGRATIONEN}
    assert "fahrtenbuch" in mig.spalten(d, "kategorien")
    assert "kategorie" in mig.spalten(d, "spenden")
    assert "datum" in mig.spalten(d, "ausgaben")                    # Migration 5 (v2.1)
    assert d.execute("SELECT 1 FROM kategorien WHERE name = ?", (OHNE_KATEGORIE,)).fetchone()
    assert sicherungen(tmp_path) == []


def test_datenbank_aus_version_1_0_wird_erweitert(tmp_path):
    pfad = tmp_path / "v10.db"
    alt = roh(pfad)
    alt.executescript(mig.SCHEMA_V1)
    alt.execute("INSERT INTO einstellungen VALUES ('startmonat', '2027-01')")
    alt.execute("INSERT INTO personen VALUES ('Anna', '0', '2027-01', NULL, NULL)")
    alt.execute("INSERT INTO kategorien (name) VALUES ('Einkauf')")
    alt.execute("INSERT INTO zahlungen (person, datum, betrag) VALUES ('Anna', '2027-01-05', '1234/100')")
    alt.commit()
    alt.close()

    d = dbm.oeffnen(str(pfad))
    assert mig.ausgefuehrt(d) == ALLE
    assert d.execute("SELECT fahrtenbuch FROM kategorien WHERE name = 'Einkauf'").fetchone()[0] == 1
    assert dbm.laden(d).ausgaben == [] and "datum" in mig.spalten(d, "ausgaben")
    assert dbm.laden(d).zahlungen[0].betrag == Fraction(1234, 100)            # alte Daten unverändert
    assert len(sicherungen(tmp_path)) == 1
    # die Sicherung ist der alte Stand (noch ohne schema_version)
    s = roh(sicherungen(tmp_path)[0])
    assert not mig.tabelle_gibt_es(s, "schema_version")
    s.close()
    d.close()


def test_datenbank_aus_version_1_1_ohne_schema_version(tmp_path):
    """1.1 hatte schon alle Spalten, aber noch keine Tabelle schema_version: nichts darf doppelt passieren."""
    pfad = tmp_path / "v11.db"
    d = roh(pfad)
    mig.aktualisieren(d, ":memory:")                 # Schema wie 1.1 ...
    d.execute("DROP TABLE schema_version")           # ... aber ohne Buchführung, wie bei 1.1
    d.execute("INSERT INTO einstellungen VALUES ('startmonat', '2027-01')")
    d.execute("INSERT INTO kategorien (name, aktiv, fahrtenbuch) VALUES ('Garten', 1, 0)")
    d.commit()
    d.close()

    d = dbm.oeffnen(str(pfad))
    assert mig.ausgefuehrt(d) == ALLE
    assert d.execute("SELECT fahrtenbuch FROM kategorien WHERE name = 'Garten'").fetchone()[0] == 0   # bleibt 0
    assert d.execute("SELECT COUNT(*) FROM kategorien WHERE name = ?", (OHNE_KATEGORIE,)).fetchone()[0] == 1
    d.close()


def test_migration_6_entfernt_das_spenden_unterkonto(tmp_path):
    """Stand von 2.2: Überträge, Startbestand des Unterkontos und Haken mit Spalte konto. Danach ist alles
    Unterkonto-Zeug weg, die übrigen Haken bleiben gültig."""
    pfad = tmp_path / "v22.db"
    d = roh(pfad)
    mig.aktualisieren(d, ":memory:", [m for m in mig.MIGRATIONEN if m.nummer <= 5])
    d.execute("INSERT INTO einstellungen VALUES ('startmonat', '2027-01'), ('unterkonto_start', '70')")
    d.execute("INSERT INTO personen VALUES ('Anna', '0', '2027-01', NULL, NULL)")
    d.execute("INSERT INTO zahlungen (person, datum, betrag) VALUES ('Anna', '2027-01-05', '63')")
    d.execute("INSERT INTO uebertraege (datum, betrag) VALUES ('2027-01-06', '20')")
    d.execute("INSERT INTO kontobuch_haken VALUES ('haupt', 'zahlungen', 1, '2027-01-05', '63'), "
              "('haupt', 'uebertraege', 1, '2027-01-06', '-20'), ('spenden', 'uebertraege', 1, '2027-01-06', '20')")
    d.commit()
    d.close()

    d = dbm.oeffnen(str(pfad))
    assert mig.ausgefuehrt(d) == ALLE
    assert not mig.tabelle_gibt_es(d, "uebertraege")
    assert dbm.einstellung(d, "unterkonto_start") is None
    assert mig.spalten(d, "kontobuch_haken") == ["tabelle", "nr", "datum", "betrag"]
    assert [z["abgehakt"] for z in dbm.kontobuch(d)[1]] == [True]              # Haken der Zahlung bleibt
    assert len(sicherungen(tmp_path)) == 1
    d.close()


def test_zweites_oeffnen_aendert_nichts(tmp_path):
    pfad = str(tmp_path / "k.db")
    d = dbm.oeffnen(pfad)
    dbm.einrichten(d, "2027-01", Fraction(0))
    d.close()
    d = dbm.oeffnen(pfad)
    assert len(d.execute("SELECT * FROM schema_version").fetchall()) == len(mig.MIGRATIONEN)
    d.close()
    assert sicherungen(tmp_path) == []


def test_datei_einer_neueren_version_wird_abgelehnt(tmp_path):
    pfad = str(tmp_path / "zukunft.db")
    dbm.oeffnen(pfad).close()
    d = roh(pfad)
    d.execute("INSERT INTO schema_version VALUES (999, 'aus der Zukunft', '2030-01-01')")
    d.commit()
    d.close()
    with pytest.raises(Fehler, match="neueren CoSpend-Version"):
        dbm.oeffnen(pfad)


def test_fehlerhafte_migration_aendert_nichts(tmp_path):
    pfad = str(tmp_path / "f.db")
    d = dbm.oeffnen(pfad)
    dbm.einrichten(d, "2027-01", Fraction(0))

    def kaputt(db):
        mig.spalte_hinzufuegen(db, "personen", "telefon", "TEXT")
        db.execute("SELECT * FROM gibt_es_nicht")                      # Fehler mitten in der Migration

    with pytest.raises(Fehler, match=f"Migration {N}"):
        mig.aktualisieren(d, pfad, mig.MIGRATIONEN + [mig.Migration(N, "kaputt", kaputt)])
    assert "telefon" not in mig.spalten(d, "personen")                 # zurückgerollt
    assert N not in mig.ausgefuehrt(d)
    assert len(sicherungen(tmp_path)) == 1                              # vorher gesichert


def test_migration_die_verweise_zerstoert_wird_abgelehnt(tmp_path):
    pfad = str(tmp_path / "v.db")
    d = dbm.oeffnen(pfad)
    dbm.einrichten(d, "2027-01", Fraction(0))
    dbm.personen_anlegen(d, [("Anna", Fraction(0))])
    d.execute("INSERT INTO zahlungen (person, datum, betrag) VALUES ('Anna', '2027-01-02', '5')")
    d.commit()

    def person_weg(db):
        db.execute("PRAGMA defer_foreign_keys = ON")
        db.execute("DELETE FROM personen WHERE name = 'Anna'")

    with pytest.raises(Fehler):
        mig.aktualisieren(d, pfad, mig.MIGRATIONEN + [mig.Migration(N, "Person weg", person_weg)])
    assert d.execute("SELECT COUNT(*) FROM personen").fetchone()[0] == 1


def test_spalte_hinzufuegen_und_entfernen(tmp_path):
    pfad = str(tmp_path / "s.db")
    d = dbm.oeffnen(pfad)
    dbm.einrichten(d, "2027-01", Fraction(0))
    dbm.personen_anlegen(d, [("Anna", Fraction(5))])

    def telefon_dazu(db):
        mig.spalte_hinzufuegen(db, "personen", "telefon", "TEXT NOT NULL DEFAULT ''")

    def telefon_weg(db):
        mig.spalte_entfernen(db, "personen", "telefon")

    mig.aktualisieren(d, pfad, mig.MIGRATIONEN + [mig.Migration(N, "telefon dazu", telefon_dazu)])
    assert d.execute("SELECT telefon FROM personen").fetchone()[0] == ""
    dbm.personen_anlegen(d, [("Ben", Fraction(0))])                    # Programm läuft mit Zusatzspalte weiter
    mig.aktualisieren(d, pfad, mig.MIGRATIONEN + [mig.Migration(N, "telefon dazu", telefon_dazu),
                                                  mig.Migration(N + 1, "telefon weg", telefon_weg)])
    assert "telefon" not in mig.spalten(d, "personen")
    assert [p.name for p in dbm.laden(d).personen] == ["Anna", "Ben"]
    assert dbm.laden(d).personen[0].startsaldo == 5


def test_spalte_mit_verweis_entfernen_baut_tabelle_neu_auf(tmp_path):
    """spenden.kategorie verweist auf kategorien – das kann SQLite nicht direkt löschen."""
    pfad = str(tmp_path / "r.db")
    d = dbm.oeffnen(pfad)
    dbm.einrichten(d, "2027-01", Fraction(0))
    d.execute("INSERT INTO kategorien (name) VALUES ('Einkauf')")
    d.execute("INSERT INTO spenden (datum, betrag, spender, zweck, kategorie) VALUES ('2027-01-03', '-5', '', 'x', 'Einkauf')")
    d.commit()
    mig.aktualisieren(d, pfad, mig.MIGRATIONEN + [
        mig.Migration(N, "weg", lambda db: mig.spalte_entfernen(db, "spenden", "kategorie"))])
    assert "kategorie" not in mig.spalten(d, "spenden")
    assert d.execute("SELECT betrag, zweck FROM spenden").fetchone()[:] == ("-5", "x")


def test_nummern_sind_eindeutig_und_lueckenlos():
    nummern = [m.nummer for m in mig.MIGRATIONEN]
    assert nummern == list(range(1, len(nummern) + 1))
