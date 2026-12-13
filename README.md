# CoSpend

Kasse für die gemeinsamen Ausgaben einer WG. Ausgaben werden nach einem Schlüssel (Anteile je Person und
Kategorie) aufgeteilt. Jede Person hat einen laufenden Kontostand, und die Summe aller Kontostände muss auf den
Cent mit dem gemeinsamen Revolut-Konto übereinstimmen. Dazu kommen eine Autoabrechnung nach gefahrenen km,
Monatsberichte (Excel, PDF, Bilder zum Teilen) und eine Statistik.

Das Programm läuft im Browser (Flask) auf dem eigenen Rechner. Alle Daten liegen in einer SQLite-Datei.

## Schnellstart

**Windows (ohne Installation):**

```powershell
# einmalig: Python (eingebettet) und Bibliotheken in den Ordner holen
powershell -ExecutionPolicy Bypass -File werkzeuge\laufzeit_einrichten.ps1
# starten
start.bat
```

Danach öffnet sich <http://127.0.0.1:5000>. Für den Einrichtungs-Schritt muss einmalig Python 3.14 installiert
sein (Befehl `py`). Danach bringt der Ordner alles selbst mit.

**Mit eigenem Python (3.12 oder neuer):**

```bash
pip install -r requirements.txt
python -m wg_kasse.app
```

**Docker:** `docker compose up -d --build`, siehe [docs/DOCKER.md](docs/DOCKER.md).

Es gibt zurzeit keine Anmeldung. Das Programm ist nur vom eigenen Rechner (`127.0.0.1`) erreichbar.

## Dokumentation

| Datei | Inhalt |
|---|---|
| [PLAN.md](PLAN.md) | alle Funktionen und Rechenregeln |
| [ANLEITUNG.txt](ANLEITUNG.txt) | Bedienung für den Kassenwart (Starten, Daten, Updates) |
| [docs/ARCHITEKTUR.md](docs/ARCHITEKTUR.md) | Aufbau in Schichten, welche Datei was macht, Tests |
| [docs/DATENBANK.md](docs/DATENBANK.md) | jede Tabelle und Spalte mit Begründung |
| [docs/SCHEMA_AENDERN.md](docs/SCHEMA_AENDERN.md) | die Datenbank ändern (Migrationen) |
| [docs/API.md](docs/API.md) | die REST-API (Swagger unter `/api/docs`) |
| [docs/DOCKER.md](docs/DOCKER.md) | Betrieb im Container |

Versionen und Änderungen stehen in der Git-Historie.

## Aufbau in Kürze

```
wg_kasse/
  ui/          Oberfläche (Seiten)          -> spricht nur mit der API
  api/         REST-API /api/v1/…           -> ruft nur die Logikschicht
  vertrag/     DTOs: was über die API geht
  dienste/     Logik: ein Anwendungsfall = eine Funktion
  logik.py     Rechenregeln der Kasse       auto.py      Autoabrechnung
  bericht.py   Berichte, Statistik, Excel   dokumente.py PDF, Bilder
  datenbank/   Speichern und Laden          migrationen.py  Schema-Versionen
tests/         Unit-, API- und Browser-Tests
```

Gerechnet wird mit exakten Brüchen (`Fraction`), gerundet nur für die Anzeige.

## Tests

```bash
pip install pytest playwright      # Playwright nur für die Browser-Tests
python -B -m pytest                 # alle Tests (-B: keine __pycache__-Ordner anlegen)
python -B -m pytest --ignore=tests/browser   # ohne Browser
```

Die Browser-Tests brauchen einen Chromium für Playwright (`python -m playwright install chromium`).
`python -m tests.browser.bildschirmfotos` erzeugt Bildschirmfotos aller Seiten mit Beispieldaten
(Ordner `../Claude/bildschirmfotos` neben dem Projektordner, nicht in Git).
