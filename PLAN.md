# CoSpend – alle Funktionen

CoSpend ersetzt die Kassen-Excel der WG. Ausgaben werden nach einem Schlüssel aufgeteilt, und jede Person
hat einen **laufenden Kontostand** (Plus = Guthaben, Minus = Schulden). Einmal im Monat trägt der
Kassenwart alles ein und schließt den Monat ab. Danach bekommen alle eine Übersicht.

Diese Datei beschreibt, **was** das Programm kann. Wie es aufgebaut ist, steht in
[docs/ARCHITEKTUR.md](docs/ARCHITEKTUR.md). Versionen und Änderungen stehen in der Git-Historie auf GitHub.

---

## 1. Grundidee

- Jeder Eintrag (Ausgabe, Einnahme, Zahlung, Spende) wird in **Posten** zerlegt: „Konto X bekommt Betrag Y“.
  Ein Konto ist eine Person oder der **Spendentopf**.
- Kontostände werden **jedes Mal aus allen Einträgen neu berechnet**. Nichts wird von Monat zu Monat
  kopiert, also kann auch nichts verrutschen.
- Es gibt **ein Revolut-Konto**. Der Spendentopf ist der Teil davon, der Spendengeld ist. Er ist eine Zahl
  im Programm, kein eigenes Konto.
- Alle Beträge sind **exakte Brüche** (100 € ÷ 3 bleibt genau ⅓). Gerundet wird nur bei der Anzeige.

---

## 2. Was gespeichert wird

| Bereich | Inhalt |
|---|---|
| **Startwerte** | Startmonat, Spendentopf zum Start |
| **Personen** | Name, Startsaldo, Einzugsmonat, Auszugsmonat, endabgerechnet ja/nein |
| **Kategorien** | Name, aktiv/inaktiv, „im Fahrtenbuch auswählbar“ (frei anlegbar und umbenennbar) |
| **Anteile** | Person × Kategorie, Wert 0–100, **gültig ab Monat** (gilt nie rückwirkend) |
| **Ausgaben** | Monat, wer hat ausgelegt, Kategorie, Betrag, Kommentar; bei Spendenausgaben auch der Tag |
| **Zahlungen** | Person, Datum laut Kontoauszug, Betrag (+ eingezahlt / − erstattet), Notiz |
| **Einnahmen** | Datum, von wem (z. B. GmbH, Verein), Kategorie, Betrag, Kommentar |
| **Spenden** | Datum, Betrag (+ eingegangen / − direkt vom Konto ausgezahlt), optional Spender und Zweck; Kategorie nur bei Auszahlungen (für die Statistik) |
| **Umbuchungen** | nur der Rundungsausgleich (unter 1 Cent) bei der Endabrechnung |
| **Fahrzeuge** | Name, Kategorie, km-Stand zu Beginn, optional Halter und Verschleißpauschale (€/km) |
| **Fahrtenbuch, Tankungen, Fixkosten, sonstige Fahrzeugkosten** | siehe Abschnitt 4.3 |
| **Autoabrechnungen** | Zeitraum und die gebuchten Ergebnisse je Fahrzeug |
| **Monatsabschlüsse** | welche Monate abgeschlossen (= gesperrt) sind |
| **Kontobuch-Haken** | welche Zeilen des Kontobuchs mit Revolut abgeglichen sind |
| **Protokoll** | jede Änderung mit Zeitpunkt, altem und neuem Wert und Grund |

Alle Daten liegen in **einer SQLite-Datei** (`daten/wg_kasse.db`). Die Tabellen sind in
[docs/DATENBANK.md](docs/DATENBANK.md) beschrieben.

---

## 3. Rechenregeln

Jede Regel steht als eigene, kurze Funktion in `wg_kasse/logik.py` (die Nummer steht im Kommentar).

### 3.1 Anteil einer Person an einer Ausgabe
```
Anteil = Betrag × (eigener Anteil in der Kategorie) ÷ (Summe aller Anteile in der Kategorie)
```
Es gelten die Anteile, die im Monat der Ausgabe gültig waren.

### 3.2 Kontostand einer Person
```
Kontostand = Startsaldo
           + eigene Auslagen
           − eigene Anteile an allen Ausgaben
           + eigene Anteile an Einnahmen
           + Zahlungen (Einzahlungen positiv, Erstattungen negativ)
           ± Ergebnisse der Autoabrechnungen
```

### 3.3 Spendentopf
```
Spendentopf = Startwert + eingegangene Spenden − Spendenausgaben (erstattet oder direkt vom Konto)
```
Bei einer Spendenausgabe bekommt die Person, die ausgelegt hat, den Betrag gutgeschrieben. Auf die
anderen wird nichts verteilt.

### 3.4 Genauigkeit
Exakte Brüche, Rundung nur für die Anzeige auf Cent. Es geht kein Cent verloren, und es entsteht
kein Rundungs-Überschuss.

### 3.5 Eingebaute Kontrollen
Bei jeder Anzeige und jedem Abschluss prüft das Programm:
1. Jede Ausgabe ist **vollständig verteilt**: Die Summe aller Anteile ergibt genau den Betrag.
2. **Kontrolle gegen das Konto:** `Summe aller Kontostände + Spendentopf = erwarteter Revolut-Stand`.
   Das gilt exakt. Nur wer die gerundeten Anzeigewerte von Hand addiert, kann ein paar Cent Abweichung
   sehen. Darauf weisen die Seiten und Berichte hin.
3. Für jede Kategorie mit Ausgaben gibt es **mindestens einen Anteil größer 0**. Sonst kann der Monat
   nicht abgeschlossen werden.
4. Auf ein **geschlossenes Konto** (endabgerechnete Person) kann nichts mehr gebucht werden.

---

## 4. Funktionen nach Menü

### 4.1 Aktueller Monat (Startseite)
- Kontostände aller Personen: Stand Vormonat, Stand jetzt, Veränderung; Spendentopf vorher/jetzt.
- **Kontrolle gegen Revolut:** der erwartete Kontostand, der mit der Revolut-App übereinstimmen muss.
- **Checkliste vor dem Abschluss:** Anzahl der Einträge je Maske, fällige Autoabrechnungen
  (am Quartalsende), mögliche Endabrechnungen, noch nicht abgehakte Kontobuch-Zeilen.
- **Monat abschließen:** Danach ist der Monat gesperrt, und es wird automatisch eine Sicherung angelegt.
- **Monat wieder öffnen** (nur den zuletzt abgeschlossenen, mit Grund).

### 4.2 Eintragen – vier Eingabetabellen
Alle Masken funktionieren wie eine Excel-Tabelle: Zeilen eintippen, unten ist immer eine leere Zeile,
Speichern übernimmt **alles oder nichts**. Fehler werden je Zeile angezeigt. Darunter stehen die
gespeicherten Einträge des Monats (**neueste oben**). Man kann sie bearbeiten und löschen.

| Maske | Wer / Von wem | Wirkung |
|---|---|---|
| **Ausgaben** | eine Person | Person bekommt den Betrag gutgeschrieben, verteilt nach dem Schlüssel der Kategorie. Ein **negativer** Betrag (z. B. Pfand zurück) belastet die Person und schreibt den Anteilen gut. |
| **Geldeingänge** | eine Person | **Zahlung** an ihr Konto (Minus = an sie zurückgezahlt) |
| | GmbH, Verein, … | **Einnahme**, gutgeschrieben nach dem Schlüssel der Kategorie |
| **Spendeneinnahmen** | Spender (darf leer bleiben = anonym) | in den Spendentopf; Zweck optional |
| **Spendenausgaben** | eine Person | Person bekommt den Betrag erstattet, der Spendentopf trägt ihn |
| | „direkt vom Revolut-Konto“ | niemand bekommt etwas, nur der Spendentopf sinkt |

- Bei Spendenausgaben ist der **Tag laut Kontoauszug** Pflicht. Dort darf auch eine **Auto-Kategorie**
  gewählt werden (z. B. Reifen aus Spenden). Dann wird nicht nach km verteilt.
- „Von wem“ schlägt Personen, GmbH, Verein und früher benutzte Namen vor.
- Beträge haben höchstens 2 Nachkommastellen („1.234“ wird als unklar abgelehnt; Tausender als
  „1.234,00“ oder „1234“). Nur die Verschleißpauschale darf feiner sein (z. B. 0,035 €/km).
- Es gibt **keine Aufteilung von Hand**. Sonderfälle trägt man als mehrere Zeilen ein.
- Beim Bearbeiten kann die Art eines Eintrags nicht wechseln (z. B. Zahlung → Einnahme). Dann löscht man
  ihn und trägt ihn neu ein.

### 4.3 Auto – Autoabrechnung für beliebig viele Fahrzeuge
Je Fahrzeug eine Seite mit den Reitern **Fahrten, Tanken, Fixkosten, Sonstige, Abrechnung** und
„Bearbeiten…“. Dazu die Seite **Gemeinsame Abrechnung** und „+ Neues Fahrzeug“.

- **Fahrtenbuch:** Monat über der Tabelle, je Fahrt der km-Stand am Ende und **„Für wen“** (Personen
  oder Kategorien wie Hausprojekt). Der km-Stand am Anfang ist automatisch das Ende der vorigen Fahrt.
  Weitere „Für wen“-Spalten kommen über „+“ im Tabellenkopf dazu und lassen sich mit „×“ wieder entfernen.
  Welche Kategorien angeboten werden, legt der Haken „im Fahrtenbuch auswählbar“ fest (Anteile → Kategorien).
  Fahrten werden in der Reihenfolge des Papier-Fahrtenbuchs eingetragen: Ein km-Stand, der nicht über dem
  letzten liegt, und Lücken werden abgelehnt. Derselbe Name zweimal in einer Fahrt wird abgelehnt.
- **Tanken** und **sonstige Kosten** (Reparatur, TÜV, …): wer hat bezahlt, wie viel.
- **Fixkosten** (Steuer, Versicherung): einmal eintragen, mit Gültigkeitszeitraum. Jede Abrechnung
  verrechnet nur den Teil, der in ihren Zeitraum fällt (bei einem Quartal 3/12). Das Programm zeigt,
  wie viel noch offen ist.
- **Rechnung** für einen Zeitraum:
  ```
  Kostenpool   = Tanken + sonstige Kosten + anteilige Fixkosten
  Preis pro km = Kostenpool ÷ gefahrene km
  ```
  Jede Person trägt `eigene km × (Preis pro km + Verschleiß)` und bekommt gutgeschrieben, was sie bezahlt
  hat. Für Kategorien wird derselbe Betrag als Ausgabe nach deren Schlüssel verteilt. Der **Halter**
  bekommt die ganze Verschleißsumme. Die Summe aller Ergebnisse ist genau 0.
- **Vorschau** (km und Kosten je Person), dann **Abrechnen**: Das Ergebnis wird im Monat gebucht, in dem
  der Zeitraum endet. Die **letzte Abrechnung kann aufgehoben** werden.
- **Gemeinsame Abrechnung** aller Fahrzeuge in einem Schritt (alles oder nichts).
- **Export** jeder Abrechnung als Excel oder PDF.
- **Bearbeiten…:** Name (die Kategorie „Auto (Name)“ wandert mit), Halter und Verschleiß (gelten ab der
  nächsten Abrechnung), km-Stand zu Beginn (nur ohne Fahrten), Löschen (nur ohne Einträge).
- **Auszug und Auto:** Wer ausgezogen, aber noch nicht endabgerechnet ist, zahlt seine km ganz normal.
  Endabgerechnete Personen werden nicht mehr belastet; ihre km tragen die anderen. Eine Zwischenabrechnung
  bis zum Auszugsmonat ist möglich (ein Zeitraum darf jede Länge haben).
- Die Kategorie eines Fahrzeugs ist nur das Etikett für die Statistik. Bei Ausgaben, Einnahmen und Anteilen
  ist sie nicht wählbar (Ausnahme: Spendenausgaben, siehe 4.2).

### 4.4 Personen & Anteile
**Personen**
- **Startwerte** (oben, solange die Kasse noch nicht eingerichtet ist): Startmonat und Spendentopf.
- Tabelle aller Personen mit Kontostand. Eine neue Person trägt man in der letzten Zeile ein (eingezogen
  ab dem offenen Monat).
- „Bearbeiten…“ je Person:
  - **Umbenennen:** Der Name wird überall ersetzt, auch in abgeschlossenen Monaten. Das Protokoll bleibt.
  - Startsaldo oder **Einzugsmonat** korrigieren, solange die betroffenen Monate offen sind.
  - **Auszug** eintragen oder zurücknehmen: Ab dem Folgemonat zählt die Person bei keinem Schlüssel mehr
    mit. Das Konto bleibt offen, z. B. für die Autoabrechnung am Quartalsende.
  - **Endabrechnung:** Das Konto wird geschlossen. Das geht, wenn der Auszugsmonat abgeschlossen ist und
    der Saldo unter 1 Cent liegt. Der Bruchteil eines Cents wird mit dem Spendentopf verrechnet
    (Umbuchung). Bei noch nicht abgerechneten Fahrten gibt es einen Hinweis, der sich bewusst übergehen lässt.
  - **Löschen**, solange die Person nirgends vorkommt.
- **Kontrolle Startbestand** (unten): Summe aller Startsalden + Spendentopf muss dem Revolut-Kontostand zum
  Start entsprechen.

**Anteile**
- Tabelle Person × Kategorie, gültig ab einem Monat. Gespeichert werden nur Änderungen, und nie rückwirkend.
- Einen Anteil in einem offenen Monat **zurücknehmen**.
- **Kategorien** (unten auf der Seite): anlegen, umbenennen (überall), aktiv/inaktiv, „im Fahrtenbuch
  auswählbar“.

### 4.5 Kontobuch
- Alle Buchungen, die das Revolut-Konto berühren (Zahlungen, Einnahmen, Spenden, Auszahlungen), in **einer
  Liste, neueste oben**, mit Saldo nach jeder Buchung. Privat ausgelegte Ausgaben stehen nicht darin.
- Oben steht der **Soll-Kontostand jetzt**: Revolut-Konto gesamt, davon Spendentopf, davon übrige Kasse.
- **Monatsfilter** und **Abhakliste**: Jede Zeile lässt sich nach dem Abgleich mit dem Revolut-Auszug
  abhaken. Offene Haken erscheinen in der Checkliste.

### 4.6 Berichte
- **Monatsberichte** (auch vergangene Monate): Kontostände, Details je Person (ausgelegt, Anteil je
  Kategorie, Zahlungen, Sonstiges), alle Einträge des Monats (Spendenausgaben markiert), Stornos,
  aufklappbare Kontoauszüge je Person.
  - **Excel:** Kontostände, wahlweise Details, ein Blatt je Person, Statistik.
  - **PDF** in zwei Fassungen: *normal* (Kontoauszüge zusammengefasst, Kostenanteile je Kategorie mit
    Prozent, Auto je Fahrzeug) und *vollständig* (jede Buchung, jede Person auf einer eigenen Seite).
- **Zum Teilen:** Bilder (PNG) für die Gruppe: **Kontostände** und **Anteile** (mit Prozent je Kategorie,
  Durchschnitt über den längsten Zeitraum).
- **Statistik** (letzte 12 Monate):
  - Ausgaben je Kategorie: zuletzt abgeschlossener Monat im Vergleich zum Vormonat und zum Durchschnitt
    der 6 Monate davor; auffällige Steigerungen (mehr als 25 %) sind gelb markiert
  - **Kosten pro voller Anteil** (Ausgaben ÷ (Summe aller Anteile ÷ 100)), damit Ein- und Auszüge nicht
    wie Preissteigerungen aussehen
  - **„Wenn alle 100 eintragen würden“:** Ø Anteil je Kategorie und was es kosten würde, wenn alle
    100 eintragen; letzte 6 Monate und ganzer Zeitraum, nur abgeschlossene Monate
  - Kontostände am Monatsende
- **Protokoll:** jede Änderung, neueste zuerst (höchstens 300 Zeilen), in lesbarer Form.

### 4.7 Backup
- Sicherungskopie der Datenbank auf Knopfdruck, Liste der letzten Sicherungen.
- Automatische Sicherungen: nach jedem Monatsabschluss und vor jedem Programm-Update (Migration).

---

## 5. Korrekturen nach dem Abschluss

- **Stornieren** (Normalfall): Ein Eintrag aus einem abgeschlossenen Monat wird im offenen Monat mit
  umgekehrtem Vorzeichen gebucht, mit Grund und Verweis. Vorher zeigt eine **Vorschau**, wessen
  Kontostand sich wie ändert.
- **Monat wieder öffnen** (Ausnahme): nur den zuletzt abgeschlossenen, mit Grund.
- Beides steht im Protokoll.

---

## 6. Schnittstelle und Betrieb

- **Bedienoberfläche im Browser** (Flask) unter `http://127.0.0.1:5000`.
- **REST-API** unter `/api/v1/…` mit JSON. Die Oberfläche benutzt dieselbe API. Beschreibung als
  **Swagger-Oberfläche** unter `/api/docs`, siehe [docs/API.md](docs/API.md).
- Oberfläche und API laufen zusammen in einem Programm oder getrennt in zwei Prozessen.
- **Migrationen:** Beim Start bringt das Programm eine ältere Datenbank selbst auf den neuen Stand
  (vorher automatische Sicherung), siehe [docs/SCHEMA_AENDERN.md](docs/SCHEMA_AENDERN.md).
- **Windows:** `start.bat` mit eingebettetem Python (einrichten mit `werkzeuge/laufzeit_einrichten.ps1`).
- **Docker:** `docker compose up`, siehe [docs/DOCKER.md](docs/DOCKER.md).
- Es gibt zurzeit **keine Anmeldung**. Das Programm ist nur vom eigenen Rechner (127.0.0.1) erreichbar.

---

## 7. Nachprüfbarkeit

- Die Rechenregeln stehen kurz und kommentiert in `logik.py` (Kasse) und `auto.py` (Autoabrechnung).
- **Tests sind Rechenbeispiele**, z. B. „3 Personen, Anteile 100/50/50, Ausgabe 40 € → 20/10/10“.
- **Vergleich mit dem Bestand:** Ein Monat aus der alten Excel und ein Quartal der alten Autoabrechnung
  werden nachgerechnet und ergeben dasselbe (bis auf Cent-Rundungen).
- Browser-Tests spielen die Oberfläche durch (Playwright).

---

## 8. Geplant

- **Anmeldung mit zwei Rollen:** ein Login zum Bearbeiten und einer nur zum Ansehen.
- **Revolut-Kontoauszug importieren** (CSV): Buchungen landen im Programm, der Kassenwart ordnet zu,
  was fehlt. Das würde die Abhakliste weitgehend ersetzen.
- Betrieb auf einem Server im Heimnetz, später eine Handy-App auf Basis derselben API.
