# Das Datenbankschema ändern – Schritt für Schritt

Jede Änderung am Schema ist eine **nummerierte Migration** in `wg_kasse/migrationen.py`.
Beim Öffnen der Datenbank führt CoSpend selbst alle Migrationen aus, die in der Datei noch fehlen. Welche das
sind, steht in der Tabelle `schema_version`.

## Was beim Öffnen passiert

1. CoSpend sucht die fehlenden Migrationen, also alle Nummern, die nicht in `schema_version` stehen.
2. Hat die Datei schon Daten, legt CoSpend **vorher eine Sicherung** an:
   `daten/sicherungen/wg_kasse_<Datum>_vor-programm-update.db`.
3. Die Migrationen laufen der Reihe nach. Jede läuft **ganz oder gar nicht**: Geht etwas schief, wird sie
   vollständig zurückgerollt, und CoSpend meldet den Fehler.
4. Nach jeder Migration prüft CoSpend, ob alle Verweise (`REFERENCES`) noch stimmen. Wenn nicht, wird die
   Migration zurückgerollt.
5. Stammt die Datei aus einer **neueren** CoSpend-Fassung (eine unbekannte Nummer steht in `schema_version`),
   wird sie nicht angefasst, sondern abgelehnt.

## Regeln

- **Nie eine bestehende Migration ändern.** Sie ist in den Dateien aller Nutzer schon gelaufen. Eine Änderung
  würde dort nie ankommen. Stattdessen eine **neue** Migration mit der nächsten Nummer anhängen.
- **Tolerant schreiben:** Eine Migration darf nichts kaputt machen, wenn ihre Änderung schon da ist. Dafür gibt es
  die Hilfen `spalte_hinzufuegen` und `spalte_entfernen`. Beide prüfen zuerst, ob die Spalte schon da ist bzw.
  noch da ist.
- **Neue Spalten brauchen einen Vorgabewert** (`DEFAULT …`) oder dürfen leer sein. Bestehende Zeilen bekommen
  diesen Wert.
- **`INSERT` immer mit Spaltennamen** schreiben: `INSERT INTO personen (name, startsaldo, …) VALUES (…)`.
  Dann funktioniert der Code auch, wenn später eine Spalte dazukommt.
- Beträge bleiben Bruch-Text (siehe [DATENBANK.md](DATENBANK.md)).

## Beispiel 1: Spalte hinzufügen

Personen sollen eine Telefonnummer bekommen.

```python
def _m7_telefon(db):
    # Telefonnummer für Rückfragen; leer = unbekannt
    spalte_hinzufuegen(db, "personen", "telefon", "TEXT NOT NULL DEFAULT ''")

MIGRATIONEN = [
    ...,
    Migration(7, "personen.telefon: Telefonnummer", _m7_telefon),
]
```

## Beispiel 2: Spalte entfernen

```python
def _m8_telefon_weg(db):
    spalte_entfernen(db, "personen", "telefon")
```

`spalte_entfernen` versucht zuerst `ALTER TABLE … DROP COLUMN`. Geht das nicht, baut es die Tabelle ohne die
Spalte neu auf und übernimmt die Daten aller anderen Spalten. Das passiert zum Beispiel, wenn die Spalte auf
eine andere Tabelle verweist. Den Neuaufbau kann man auch selbst anstoßen, z. B. um einen Spaltentyp zu ändern:
`tabelle_neu_aufbauen(db, tabelle, "CREATE TABLE {tabelle} (…)", [Spalten, die übernommen werden])`.

## Beispiel 3: Daten umstellen

Eine Migration darf auch Daten ändern, z. B. Werte in einer neuen Spalte aus alten Spalten berechnen.
Sie läuft in einer Transaktion. Wirft sie einen Fehler, bleibt alles, wie es war.

## Checkliste für eine Schemaänderung

1. Neue Migration mit der **nächsten Nummer** in `migrationen.py` schreiben und in `MIGRATIONEN` anhängen.
2. Den Datenzugriff in `wg_kasse/datenbank/` (Lesen/Schreiben) und gegebenenfalls `logik.py` anpassen.
3. Wenn die Spalte über die API sichtbar sein soll: das DTO in `vertrag/dtos.py` erweitern. Für ältere Programme
   **nur neue Felder mit Vorgabewert** hinzufügen. Unbekannte Felder werden beim Lesen ignoriert.
4. In `tests/test_migrationen.py` einen Test ergänzen: Eine Datei mit altem Stand wird richtig erweitert, und
   ihre Daten bleiben erhalten. `migrationen.SCHEMA_V1` ist das eingefrorene Grundschema (Migration 1).
5. [DATENBANK.md](DATENBANK.md) ergänzen (Spalte **mit Begründung**, Tabelle „Migrationen bisher“).
6. Alle Tests laufen lassen. Zusätzlich auf einer **Kopie** der echten Datenbank ausprobieren, nie auf dem
   Original.
