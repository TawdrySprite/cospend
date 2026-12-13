# CoSpend – Aufbau (Architektur)

## Die Schichten

Jede Schicht spricht **nur mit der Schicht direkt darunter**. Ein Test (`tests/test_architektur.py`)
liest die Importe jeder Datei und schlägt fehl, wenn eine Schicht an einer anderen vorbeigreift.

```
Browser
  │
┌─┴──────────────────────────────────────────────────────────────────────────┐
│ Oberfläche        wg_kasse/ui/            Seiten, Formulare, Menü          │
│                   wg_kasse/templates/     HTML-Vorlagen                    │
│                   wg_kasse/static/        Stil (CSS) und Skripte (JS)      │
│                   rechnet nichts, prüft nichts, kennt die Datenbank nicht   │
└─┬──────────────────────────────────────────────────────────────────────────┘
  │  REST + JSON, Daten in Form der DTOs (wg_kasse/vertrag/)
  │  ui/client.py ist der einzige Weg
┌─┴──────────────────────────────────────────────────────────────────────────┐
│ REST-API          wg_kasse/api/           /api/v1/…  (Swagger: /api/docs)  │
│                   endpunkte.py: alle Endpunkte in einer Tabelle             │
│                   übersetzt nur: HTTP/JSON <-> Funktionsaufruf, Fehlercodes  │
└─┬──────────────────────────────────────────────────────────────────────────┘
  │  Python-Funktionsaufrufe, Rückgabe: DTOs
┌─┴──────────────────────────────────────────────────────────────────────────┐
│ Logik             wg_kasse/dienste/       ein Anwendungsfall = eine Funktion│
│                   Eingaben lesen ("12,50", "3.1."), prüfen, rechnen lassen  │
│   Rechenregeln:   logik.py (Kontostände), auto.py (Autoabrechnung),         │
│                   bericht.py / dokumente.py (Berichte, Excel, PDF, Bilder)  │
│   Hilfen:         monate.py (Monate rechnen), anzeige.py (Beträge zeigen)   │
└─┬──────────────────────────────────────────────────────────────────────────┘
  │
┌─┴──────────────────────────────────────────────────────────────────────────┐
│ Datenzugriff      wg_kasse/datenbank/     Speichern/Laden, Schutzregeln,    │
│                                           Protokoll                         │
│                   wg_kasse/migrationen.py Schema-Versionen                  │
│                   wg_kasse/sicherung.py   Sicherungskopien                  │
│                   daten/wg_kasse.db       die SQLite-Datei                  │
└────────────────────────────────────────────────────────────────────────────┘
```

### Was darf wer importieren? (wird getestet)

| Schicht | darf importieren | darf NICHT |
|---|---|---|
| `ui/` | `vertrag`, `anzeige` (nur Zahlen formatieren), eigene `ui.*` | `datenbank`, `dienste`, `logik`, `migrationen`, `api`, `sqlite3` |
| `api/` | `dienste`, `vertrag`, eigene `api.*` | `datenbank`, `migrationen`, `sqlite3` |
| `dienste/` | `datenbank`, Rechenregeln, Hilfen, `vertrag` | Flask, HTTP, `ui`, `api` |
| `datenbank/`, `migrationen`, Rechenregeln, Hilfen | einander | `dienste`, `vertrag`, `ui`, `api`, Flask |
| `vertrag/` | nur die Namen der besonderen Konten aus `logik` | alles andere |

## Die Dateien

| Ordner / Datei | Inhalt |
|---|---|
| `app.py` | baut Oberfläche + API zu einem Programm zusammen (für `start.bat`) |
| `start.py` | startet API und Oberfläche getrennt (für Docker) |
| `ui/__init__.py` | baut die Oberfläche zusammen (`create_ui`) |
| `ui/seiten/` | je Menüpunkt eine Datei mit den Seiten: `uebersicht`, `eintragen`, `auto`, `personen`, `anteile`, `kontobuch`, `berichte`. Jede meldet ihre Seiten mit `routen(app)` an; der Endpunktname ist der Funktionsname (`url_for("kontobuch")`). |
| `ui/menue.py` | das Menü und welcher Punkt aktiv ist |
| `ui/hilfen.py` | gemeinsame Hilfen der Seiten (Status, Auswahllisten, Meldungen, Dateien) |
| `ui/filter.py` | Anzeige-Filter für die Vorlagen (`euro`, `pm`, `datum` …) |
| `ui/client.py` | der Weg zur API: im selben Prozess oder über HTTP |
| `ui/masken.py` | Spalten der Eingabetabellen |
| `templates/`, `static/` | HTML-Vorlagen; Stil (`style.css`) und Skripte (`cospend.js`, `tabelle.js`, `kontobuch.js`) |
| `api/endpunkte.py` | Tabelle aller Endpunkte (Adresse, Methode, Gruppe, Funktion) |
| `api/openapi.py` | Swagger-Beschreibung, erzeugt aus der Tabelle und den DTOs |
| `vertrag/dtos.py` | die DTO-Klassen |
| `vertrag/umwandeln.py` | DTO ↔ JSON, JSON-Schema |
| `dienste/` | je Menüpunkt eine Datei: `eintraege`, `uebersicht`, `anteile`, `einrichtung`, `personen`, `fahrzeuge`, `berichte`, `kontobuch`; dazu `eingaben` (Eingaben lesen), `hilfen`, `status` |
| `logik.py` | Rechenregeln der Kasse: Posten, Verteilung, Kontostände, Kontrolle |
| `auto.py` | Rechenregeln der Autoabrechnung |
| `bericht.py` | Monatsbericht, Statistik, Excel |
| `dokumente.py` | PDF und Bilder (PNG) |
| `monate.py` | Monate rechnen (`"2027-01"` → nächster Monat, Monatsliste, Monatsname) |
| `anzeige.py` | Beträge und Prozente für die Anzeige formatieren (nur hier wird gerundet) |
| `datenbank/` | `basis` (Verbindung, Einstellungen, Protokoll), `laden`, `pruefen`, `abschluss`, `eintraege`, `kontobuch`, `fahrzeuge`, `personen`, `kategorien`, `anteile` |
| `migrationen.py` | nummerierte Schema-Änderungen |
| `sicherung.py` | Sicherungskopie der Datenbank |

## Der Vertrag: DTOs (`vertrag/`)

DTO = *Data Transfer Object*, ein einfacher Datenbehälter (Python-`dataclass`) ohne Logik. Oberfläche und API
benutzen **dieselben** Klassen:

- `nach_json(dto)`: DTO → JSON (die API antwortet so)
- `aus_json(Klasse, json)`: JSON → DTO (die Oberfläche liest so; fehlt ein Pflichtfeld oder passt ein Typ
  nicht, gibt es einen Fehler mit dem Feldnamen)
- `json_schema(Klasse)`: die Beschreibung für Swagger. Sie kommt aus denselben Klassen und kann deshalb nicht
  veralten.

**Beträge** sind in Python exakte Brüche (`Fraction`) und in JSON Text wie `"1234/100"` (= 12,34 €) oder
`"100/3"`. So geht auf dem Weg über die Schnittstelle kein Bruchteil eines Cents verloren. Gerundet wird
erst ganz am Ende, in der Anzeige.

**Eingaben** (z. B. `"12,50"`, Tag `"3"`) schickt die Oberfläche als Text, so wie sie eingetippt wurden.
Gelesen und geprüft werden sie in der Logikschicht, damit jedes Programm, das die API benutzt, dieselben
Regeln bekommt.

## Zwei Arten zu starten

| | `start.bat` (eigener Rechner) | Docker (`docker compose up`) |
|---|---|---|
| Programme | **eines**: Oberfläche + API (`app.py`) | **zwei** Container: `api` und `oberflaeche` (`start.py`) |
| Weg Oberfläche → API | direkt im Prozess (WSGI, ohne Netzwerk) | echtes HTTP im Docker-Netz (`http://api:8000`) |
| Adressen | `http://127.0.0.1:5000` (Seiten) und `…:5000/api/…` (API, Swagger) | `127.0.0.1:5000` (Seiten), `127.0.0.1:8000/api/docs` (Swagger) |
| Datenbank | `daten/wg_kasse.db` | Volume `cospend-daten` → `/daten/wg_kasse.db` |

In beiden Fällen sind die Anfragen der Oberfläche an die API **dieselben**. Der Test `tests/test_getrennt.py`
startet API und Oberfläche als zwei getrennte Server und prüft den Weg über echtes HTTP.

## Anmeldung

Zurzeit gibt es **keine Anmeldung**. Beide Starter binden nur an `127.0.0.1`, das Programm ist also nur vom
eigenen Rechner erreichbar. Geplant sind zwei Rollen: Bearbeiten und nur Ansehen.

## Tests je Schicht

| Datei | Schicht | prüft |
|---|---|---|
| `test_logik.py`, `test_auto.py` | Rechenregeln | Rechenbeispiele zum Nachrechnen |
| `test_vergleich_excel_*.py` | Rechenregeln | ein Monat und ein Quartal aus den alten Excel-Dateien |
| `test_datenbank*.py` | Datenzugriff | Schutzregeln, Protokoll |
| `test_migrationen.py` | Datenzugriff | Schema-Versionen, Sicherung, Spalten hinzu/weg |
| `test_dienste.py` | Logik | Eingaben lesen, Zeilennummern, DTOs |
| `test_dokumente.py` | Logik | Berichte, Excel, PDF, Bilder |
| `test_api.py` | REST-API | Vertrag, Fehlercodes 400/404/405/409/422, Dateien, Swagger |
| `test_vertrag.py` | Vertrag | JSON hin und zurück exakt, Schema |
| `tests/oberflaeche/` | Oberfläche (durch alle Schichten, Flask-Testclient) | je Menüpunkt eine Datei (`test_eintragen.py`, `test_fahrzeugseiten.py`, `test_personenseite.py`, `test_anteilseite.py`, `test_kontobuchseite.py`, `test_menue.py`), dazu `test_sperren.py` (abgeschlossene Monate, Stornos), `test_ablaeufe.py` (typische Abläufe) und `test_gesamtszenario.py`; gemeinsame Startdaten in `conftest.py` |
| `tests/browser/` | Oberfläche im echten Browser (Playwright) | wie ein Mensch klickt und tippt |
| `test_getrennt.py` | alles | getrennte Server über HTTP |
| `test_architektur.py` | alles | wer was importieren darf |

Alle Tests: `python -m pytest`. Ohne Browser-Tests: `python -m pytest --ignore=tests/browser`.
