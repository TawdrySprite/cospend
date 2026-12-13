# CoSpend – REST-API (v1)

Die vollständige, immer aktuelle Beschreibung ist **Swagger**:

- `http://127.0.0.1:5000/api/docs` (Start mit `start.bat`)
- `http://127.0.0.1:8000/api/docs` (Docker)

Dort sieht man alle Endpunkte und die Felder jedes DTOs. Mit „Try it out“ kann man Endpunkte direkt ausprobieren.
Die Beschreibung als JSON (OpenAPI 3.0) gibt es unter `/api/openapi.json`. Sie wird aus `wg_kasse/api/endpunkte.py`
und `wg_kasse/vertrag.py` erzeugt.

## Anmeldung

Basic Auth mit dem Zugang `[api]` aus `daten/zugang.ini`, bei Docker `COSPEND_API_BENUTZER/_PASSWORT`.
Swagger fragt beim Öffnen danach.

```
curl -u api:PASSWORT http://127.0.0.1:5000/api/v1/status
```

## Regeln

| Thema | Regel |
|---|---|
| Adressen | alle unter `/api/v1/…`; bei einer inkompatiblen Änderung käme `/api/v2` dazu |
| Beträge in Antworten | exakter Bruch als Text: `"1234/100"` = 12,34 €, `"100/3"` = 33,333… € |
| Beträge/Daten in Anfragen | Text wie eingetippt: `"12,50"`, `"1.234,56"`, Tag `"3"` oder `"3.1."`; gelesen wird in der Logikschicht |
| Monate | `"JJJJ-MM"` |
| Namen in Adressen | Personen und Fahrzeuge dürfen kein `/` enthalten; Kategorien stehen immer am Ende (`PATCH /kategorien/Haus%2FGarten`) |
| neue Felder | können in neuen Versionen dazukommen; unbekannte Felder ignorieren |

## Antworten und Fehler

| Code | Bedeutung | Inhalt |
|---|---|---|
| 200 / 201 | OK / angelegt | DTO als JSON, bei Exporten die Datei (Excel, PDF, PNG) |
| 400 | Anfrage passt nicht zum Vertrag (Feld fehlt, falscher Typ, kein JSON) | `FehlerDTO` |
| 401 | nicht angemeldet | |
| 404 | Adresse oder Sache unbekannt | `FehlerDTO` |
| 405 | Methode für diese Adresse nicht erlaubt | `FehlerDTO` |
| 409 | eine Regel verbietet es (z. B. Monat abgeschlossen, Anteile fehlen) | `FehlerDTO.fehler` = Text für Menschen |
| 422 | Eingaben falsch | `FehlerDTO.zeilen` = `{Zeilennummer ab 0: Meldung}` bei Tabellen, `felder` bei Anteilen |

Tabellen werden **ganz oder gar nicht** gespeichert. Ist eine Zeile falsch, wird nichts gespeichert, und die
Antwort nennt jede falsche Zeile. Die Nummer bezieht sich auf die geschickte Liste, leere Zeilen zählen mit.

## Beispiele

```
# Ausgaben eintragen
POST /api/v1/masken/ausgaben
{"monat": "2027-01", "zeilen": [
   {"wer": "Anna", "kategorie": "Einkauf", "betrag": "30,00", "kommentar": "Markt"},
   {"wer": "Ben", "kategorie": "Einkauf", "betrag": "12,5"}]}
-> 201 {"text": "", "anzahl": 2, "datei": ""}

# Geldeingänge: Person -> Zahlung, sonst Einnahme (nach dem Schlüssel der Kategorie)
POST /api/v1/masken/geldeingaenge
{"monat": "2027-01", "zeilen": [{"datum": "3", "von": "GmbH", "betrag": "500", "kategorie": "Hausprojekt"}]}

# Spenden: eigene Masken
POST /api/v1/masken/spendeneinnahmen
{"monat": "2027-01", "zeilen": [{"datum": "5", "betrag": "20", "spender": "", "zweck": "Spendendose"}]}
POST /api/v1/masken/spendenausgaben          (Tag immer Pflicht)
{"monat": "2027-01", "zeilen": [{"datum": "9", "wer": "Anna", "betrag": "10", "kommentar": "Saatgut"},
                                {"datum": "9", "wer": "Spendenkonto (direkt)", "betrag": "50", "kommentar": "Tafel"}]}

# Anteile ab Februar
PUT /api/v1/anteile
{"monat": "2027-02", "werte": {"Anna|Einkauf": "100", "Ben|Einkauf": "50"}}

# Kontostände
GET /api/v1/uebersicht
-> {"personen": [{"name": "Anna", "vorher": "50", "jetzt": "113/2", "status": ""}, …], …}

# Monat abschließen
POST /api/v1/monate/2027-01/abschluss
```

## Gruppen

| Gruppe | Endpunkte |
|---|---|
| Allgemein | `status`, `auswahl`, `uebersicht`, `sicherungen` |
| Monate | Monatsbericht, Abschluss, Wieder-Öffnen, Excel, PDF, Bilder |
| Einträge | Masken lesen/speichern/ändern, löschen, Storno-Vorschau, stornieren |
| Anteile | lesen, setzen, zurücknehmen |
| Einrichtung | Startwerte, Unterkonto, Personen/Kategorien/Fahrzeuge anlegen, Kategorien ändern, Fahrzeug ändern (`PATCH /fahrzeuge/{name}`, seit 2.2) – die Oberfläche hat seit 2.2 keine Seite „Einrichtung“ mehr, die API-Gruppe heißt aus Verträglichkeit weiter so |
| Personen | Liste, ändern, löschen, Auszug, Endabrechnung |
| Fahrzeuge | Einträge, Vorschau, Abrechnen, Aufheben, Export, gemeinsame Abrechnung |
| Berichte | Statistik, Kontobuch, Haken, Überträge, Protokoll |
