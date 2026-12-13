# CoSpend – Aufbau (Architektur) seit Version 2.0

## Die Schichten

Jede Schicht spricht **nur mit der Schicht direkt darunter**. Ein Test (`tests/test_architektur.py`)
liest die Importe jeder Datei und schlägt fehl, wenn eine Schicht an einer anderen vorbeigreift.

```
Browser
  │  Basic Login: Zugang [oberflaeche]
┌─┴──────────────────────────────────────────────────────────────────────────┐
│ Oberfläche        wg_kasse/ui/            Seiten, Formulare, Menü          │
│                   wg_kasse/templates/     HTML-Vorlagen                    │
│                   rechnet nichts, prüft nichts, kennt die Datenbank nicht   │
└─┬──────────────────────────────────────────────────────────────────────────┘
  │  REST + JSON, Daten in Form der DTOs (wg_kasse/vertrag.py)
  │  Basic Login: Zugang [api]           – ui/client.py ist der einzige Weg
┌─┴──────────────────────────────────────────────────────────────────────────┐
│ REST-API          wg_kasse/api/           /api/v1/…  (Swagger: /api/docs)  │
│                   endpunkte.py: alle Endpunkte in einer Tabelle             │
│                   übersetzt nur: HTTP/JSON <-> Funktionsaufruf, Fehlercodes  │
└─┬──────────────────────────────────────────────────────────────────────────┘
  │  Python-Funktionsaufrufe, Rückgabe: DTOs
┌─┴──────────────────────────────────────────────────────────────────────────┐
│ Logik             wg_kasse/dienste.py     ein Anwendungsfall = eine Funktion│
│                   Eingaben lesen ("12,50", "3.1."), prüfen, rechnen lassen  │
│   Rechenregeln:   logik.py (Kontostände), auto.py (Autoabrechnung),         │
│                   bericht.py / dokumente.py (Berichte, Excel, PDF, Bilder)  │
└─┬──────────────────────────────────────────────────────────────────────────┘
  │
┌─┴──────────────────────────────────────────────────────────────────────────┐
│ Datenzugriff      wg_kasse/datenbank.py   Speichern/Laden, Schutzregeln,    │
│                                           Protokoll                         │
│                   wg_kasse/migrationen.py Schema-Versionen                  │
│                   daten/wg_kasse.db       die SQLite-Datei                  │
└────────────────────────────────────────────────────────────────────────────┘
```

### Was darf wer importieren? (wird getestet)

| Schicht | darf importieren | darf NICHT |
|---|---|---|
| `ui/` | `vertrag`, `anzeige` (nur Zahlen formatieren), `anmeldung`, eigene `ui.*` | `datenbank`, `dienste`, `logik`, `migrationen`, `api`, `sqlite3` |
| `api/` | `dienste`, `vertrag`, `anmeldung`, eigene `api.*` | `datenbank`, `migrationen`, `sqlite3` |
| `dienste.py` | `datenbank`, Rechenregeln, `vertrag` | Flask, HTTP, `ui`, `api` |
| `datenbank.py`, Rechenregeln | einander | `dienste`, `vertrag`, `ui`, `api`, Flask |
| `vertrag.py` | nur die Namen der besonderen Konten aus `logik` | alles andere |

## Der Vertrag: DTOs (`vertrag.py`)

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
| Zugangsdaten | `daten/zugang.ini` (beim ersten Start zufällig erzeugt) | Umgebungsvariablen aus `.env` |
| Datenbank | `daten/wg_kasse.db` | Volume `cospend-daten` → `/daten/wg_kasse.db` |

In beiden Fällen sind die Anfragen der Oberfläche an die API **dieselben**. Der Test `tests/test_getrennt.py`
startet API und Oberfläche als zwei getrennte Server und prüft den Weg über echtes HTTP.

## Login (Basic Auth)

- **Oberfläche**: Der Browser fragt einmal nach Benutzer und Passwort (Zugang `[oberflaeche]`).
- **API**: Die Oberfläche meldet sich mit dem Zugang `[api]` an. Swagger und andere Programme brauchen denselben
  Zugang. Der Browser-Login gilt für die API **nicht**.
- Ohne Login startet CoSpend nicht. Nur die Tests erzeugen die Anwendung ohne Zugang.
- **Wichtig:** Basic Auth verschlüsselt das Passwort nicht. Auf `127.0.0.1` ist das in Ordnung. Auf einem Server
  muss **HTTPS** davorstehen, z. B. ein Reverse-Proxy wie Caddy oder nginx.

## Tests je Schicht

| Datei | Schicht | prüft |
|---|---|---|
| `test_logik.py`, `test_auto.py`, `test_datenbank*.py` | Rechenregeln, Datenzugriff | Regeln, Schutz, Protokoll |
| `test_migrationen.py` | Datenzugriff | Schema-Versionen, Sicherung, Spalten hinzu/weg |
| `test_dienste.py` | Logik | Eingaben lesen, Zeilennummern, DTOs |
| `test_api.py` | REST-API | Login, Vertrag, Fehlercodes 400/401/404/405/409/422, Dateien, Swagger |
| `test_vertrag.py` | Vertrag | JSON hin und zurück exakt, Schema |
| `test_app.py`, `test_grenzfaelle.py`, `test_korrekturen.py`, `tests/browser/` | Oberfläche (durch alle Schichten) | jede Seite wie ein Mensch |
| `test_getrennt.py` | alles | getrennte Server über HTTP, Login |
| `test_architektur.py` | alles | wer was importieren darf |
