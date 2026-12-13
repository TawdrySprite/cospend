# Plan: CoSpend (Ablösung der CoSpend-Excel)

Stand: 02.12.2026 – **Version 2.1.0**: Spenden-Masken wieder getrennt. Davor 2.0.0 (Schichten, REST-API, Login, Migrationen, Docker; Abschnitt 11, Aufbau in docs/ARCHITEKTUR.md). Freigegeben am 01.12.2026, wird phasenweise umgesetzt (siehe Abschnitt 9).

---

## 1. Ziel

Ein Programm, das die Ausgaben der WG nach einem Schlüssel aufteilt und für jede Person einen
**laufenden Kontostand** führt (Plus = Guthaben, Minus = Schulden). Einmal im Monat trägt der
Kassenwart alles ein und schließt den Monat ab. Danach bekommen alle eine Übersicht.

Die Logik soll so einfach und nachvollziehbar sein, dass der Kassenwart sie selbst prüfen kann.

---

## 2. Was das Programm speichert

| Bereich | Inhalt |
|---|---|
| **Personen** | Name, aktiv/inaktiv, Startsaldo |
| **Kategorien** | Name, aktiv/inaktiv, **im Fahrtenbuch auswählbar** ja/nein (frei anlegbar und umbenennbar, z. B. Grundversorgung, Vegan, Hausprojekt …) |
| **Anteile** | Person × Kategorie, Wert 0–100, **gültig ab Monat** (gilt nie rückwirkend) |
| **Ausgaben** | Monat, Betrag, Kommentar, *wer hat ausgelegt*, *Ziel*, *bezahlt aus* (siehe unten) |
| **Zahlungen** | Person, **Datum laut Kontoauszug**, Betrag (+ eingezahlt / − erstattet), Notiz (z. B. „Vorauszahlung“) |
| **Spenden** | **Datum laut Kontoauszug**, Betrag, *optional* Spender und Zweck/Kommentar (z. B. „Gäste, Küche“) |
| **Einnahmen** | **Datum laut Kontoauszug**, Betrag, Gegenpartei (z. B. GmbH), Kommentar, Kategorie (gutgeschrieben nach deren Schlüssel) |
| **Fahrzeuge** | siehe Abschnitt 5 |
| **Monatsabschlüsse** | welcher Monat abgeschlossen ist (abgeschlossen = gesperrt) |
| **Änderungsprotokoll** | jede Änderung mit Datum, altem und neuem Wert und Grund |

**Ausgabe – Ziel und Herkunft des Geldes:**
- **Ziel** ist entweder eine *Kategorie* (wird nach deren Schlüssel verteilt) oder eine *Person*
  (wird nur ihr angerechnet).
- **Bezahlt aus** ist entweder *Umlage* (der Normalfall) oder *Spendentopf*.
- **Einnahmen** (z. B. Erstattungen der GmbH) gehen auf das Revolut-Konto. Sie haben **keinen
  Zahler** und werden direkt auf alle verteilt, die es betrifft, nach dem Schlüssel einer
  Kategorie oder in Teilen. Alle Betroffenen bekommen ihren Anteil gutgeschrieben. Die Einnahme
  erscheint automatisch im Kontobuch (Abschnitt 4).
- Ein virtuelles Huhn oder eine virtuelle Katze ist nicht mehr nötig.

**Keine Aufteilung von Hand (seit v1.1, Wunsch der WG):** Eine Ausgabe wird immer nach dem Schlüssel
ihrer Kategorie verteilt – oder, mit dem Haken „aus Spenden erstatten“, ganz vom Spendentopf getragen.
Seltene Sonderfälle (z. B. halb aus Spenden) werden als mehrere Zeilen eingetragen und im Kommentar
erklärt. Intern gibt es nur noch drei Verteilungen, und die setzt das Programm selbst: *nach Schlüssel*,
*aus dem Spendentopf* und (nur in der Autoabrechnung) *nach km*.

**Zwei Eingabemasken (seit v1.1):**
- **Ausgaben** (auch aus Spenden). „Wer hat bezahlt“: eine Person – oder **„Spendenkonto (direkt)“**.
  - Person → bekommt den Betrag gutgeschrieben, verteilt nach dem Schlüssel der Kategorie;
  - Person + Haken **„aus Spenden erstatten“** → bekommt den Betrag gutgeschrieben, der Spendentopf trägt ihn
    (Kategorie freiwillig, nur für die Statistik);
  - „Spendenkonto (direkt)“ → niemand bekommt etwas erstattet, nur der Spendentopf sinkt (Tag laut
    Kontoauszug ist Pflicht; intern eine Spende mit Minus).
- **Geldeingänge** – eine Art muss man nicht wählen:
  - Haken **„Spende“** → in den Spendentopf (Von wem darf leer bleiben = anonym);
  - Von wem = eine **Person** → Zahlung an ihr Konto (Minus = an sie zurückgezahlt);
  - Von wem = jemand anderes (**GmbH, Verein** …) → Einnahme, gutgeschrieben nach dem Schlüssel der Kategorie.
  „Von wem“ schlägt die Personen, GmbH, Verein und früher benutzte Namen vor.
- Gespeicherte Einträge stehen **neueste oben** (auch auf den Fahrzeugseiten). Beim Bearbeiten kann die
  Art nicht wechseln (z. B. Zahlung → Einnahme): dann löschen und neu eintragen.

---

## 3. Rechenregeln

### 3.1 Anteil einer Person an einer Ausgabe
```
Anteil = Betrag × (eigener Anteil in der Kategorie) ÷ (Summe aller Anteile in der Kategorie)
```
Es gelten die Anteile, die im Monat der Ausgabe gültig waren.

### 3.2 Kontostand einer Person
```
Kontostand = Startsaldo
           + Summe der eigenen Auslagen
           − Summe der eigenen Anteile an allen umgelegten Ausgaben
           + Summe der Zahlungen (Einzahlungen positiv, Erstattungen negativ)
```
Der Kontostand wird **jedes Mal aus allen Einträgen neu berechnet**. Werte werden nicht von Monat
zu Monat kopiert, deshalb können auch keine Spalten verrutschen.

### 3.3 Spendentopf
```
Spendentopf = Startwert + Summe der Spenden − Summe der Ausgaben „aus Spendentopf“
```
Wird eine Ausgabe aus dem Spendentopf bezahlt, bekommt die Person, die ausgelegt hat, den Betrag
gutgeschrieben. Auf die anderen wird nichts verteilt.

### 3.4 Genauigkeit
Das Programm rechnet mit **exakten Brüchen** (100 € ÷ 3 bleibt genau ⅓). Gerundet wird nur bei
der Anzeige auf zwei Nachkommastellen. Dadurch geht kein Cent verloren, und es entsteht kein
Rundungs-Überschuss.

### 3.5 Eingebaute Kontrollen
Bei jeder Vorschau und jedem Abschluss prüft das Programm:
1. **Jede Ausgabe ist vollständig verteilt.** Die Summe aller Anteile ergibt genau den Betrag.
2. **Kontrolle gegen das Konto:**
   `Summe aller Personen-Kontostände + Spendentopf = erwarteter Revolut-Stand`.
   Diese Zahl vergleichst du mit der Revolut-App.
3. **Für jede Kategorie mit Ausgaben gibt es mindestens einen Anteil größer 0.** Sonst gibt es eine
   Warnung, und der Monat kann nicht abgeschlossen werden.
4. **Auszug in zwei Schritten:**
   - **Auszug:** Ab dem Folgemonat zählt die Person bei keinem Schlüssel mehr mit. Ihr Konto
     bleibt offen, z. B. für die Autoabrechnung am Quartalsende.
   - **Endabrechnung:** Das Konto wird geschlossen. Das geht erst, wenn der Auszugsmonat
     abgeschlossen ist und der Saldo **unter 1 Cent** liegt. Der verbleibende Bruchteil eines Cents
     wird mit dem Spendentopf verrechnet (Umbuchung). Danach steht die Person auf genau 0.
   - Auf ein geschlossenes Konto kann nichts mehr gebucht werden, auf keinem Weg.

Hinweis: Die Kontrolle (Punkt 2) gilt **exakt**, ohne jeden Rest. Einzelne Kontostände können
Bruchteile von Cents haben, ihre Summe aber nie. Nur wenn man die **gerundeten** Anzeigewerte von
Hand addiert, kann die Summe um wenige Cent vom Revolut-Stand abweichen. Darauf weist die
Monatsübersicht hin.

---

## 4. Monatsablauf

1. Ausgaben eintragen
2. Zahlungen (wie auf dem Konto eingegangen bzw. ausgezahlt) und Spenden eintragen
3. Falls nötig, Anteile ab dem nächsten Monat ändern
4. Falls ein Quartal endet: Autoabrechnung erzeugen (siehe Abschnitt 5)
5. **Vorschau** ansehen: neue Kontostände, Kontrollen, Zahl für den Abgleich mit Revolut
6. **Monat abschließen**. Der Monat wird gesperrt, und die Monatsübersicht entsteht.

### Kontobuch (Abgleich mit Revolut)
Eine Liste, die aufgebaut ist **wie der Kontoauszug bei Revolut**: alle Einträge, bei denen Geld
auf das Konto kam oder es verlassen hat, sortiert nach Datum.

| Datum | Gegenpartei | Art | Betrag | Saldo danach |
|---|---|---|---|---|
| 03.12. | Linette | Zahlung (Vorauszahlung) | +229,00 | 838,57 |
| 05.12. | Sarah | Spende | +110,00 | 948,57 |
| 10.12. | Timo | Erstattung | −48,20 | 900,37 |

- Das Kontobuch ist eine **reine Kontrollansicht**. Es entsteht automatisch aus den Einträgen,
  separat eingetragen wird dafür nichts.
- Im Normalfall stimmt der letzte Saldo mit Revolut überein, und man muss nicht hineinschauen.
  Gibt es eine Abweichung, vergleicht man die Liste Zeile für Zeile mit dem Revolut-Auszug. Die
  Spalte „Saldo danach“ zeigt den Tag, ab dem es nicht mehr passt.
- **Spenden-Unterkonto:** Bei Revolut ist der Spendentopf ein Unterkonto desselben Kontos. Der
  Abgleich der Kontostände erfolgt über die **Gesamtsumme** (Hauptkonto + Unterkonto).
  *Geändert am 02.12.2026 (Daniel):* Alle Eingänge landen zuerst im Hauptkonto; Spenden werden
  einzeln oder gesammelt aufs Unterkonto geschoben. Damit das **Kontobuch** Zeile für Zeile mit
  beiden Revolut-Auszügen verglichen werden kann, werden diese **Überträge** im Kontobuch eingetragen
  (ändern keinen Kontostand). Das Kontobuch zeigt Hauptkonto und Spenden-Unterkonto getrennt, mit
  Monatsauswahl und **Abhakliste**, und nennt, wie viel noch übertragen werden muss
  (Soll = Spendentopf, Ist = Startbestand Unterkonto + Überträge + Auszahlungen direkt vom Konto).
  *Geändert am 13.12.2026:* Es gibt nur **ein** Revolut-Konto. Der Spendentopf ist nur eine Zahl im
  Programm (der Teil des Kontostands, der Spendengeld ist), kein eigenes Konto. Überträge, Startbestand
  des Unterkontos und der Hinweis „noch X € übertragen“ sind entfallen. Das Kontobuch ist eine einzige
  Liste (neueste Buchung oben) und zeigt oben den Soll-Kontostand: Revolut-Konto gesamt, davon
  Spendentopf, davon übrige Kasse.
- Ausgaben, die jemand privat ausgelegt hat, stehen **nicht** im Kontobuch, weil sie das Konto
  nicht berühren. Sie wirken nur auf die Kontostände der Personen.
- Später (Phase „später“): Revolut-Auszug als CSV einlesen. Das Programm hakt dann automatisch ab,
  was übereinstimmt, und zeigt den Rest.

### Korrekturen nach dem Abschluss
- **Normalfall:** eine Korrekturbuchung im aktuellen Monat (Storno und neuer Eintrag) mit Verweis
  auf den ursprünglichen Monat.
- **Ausnahme:** einen Monat wieder öffnen. Dazu muss ein Grund angegeben werden. Vorher zeigt das
  Programm, wessen Kontostand sich wie stark ändert.
- Beides wird im Änderungsprotokoll festgehalten.

---

## 5. Autoabrechnung (eigener Programmteil, beliebig viele Fahrzeuge)

**Pro Fahrzeug:** Name, Abrechnungszeitraum (z. B. ein Quartal), Fixkosten pro Jahr (Steuer,
Versicherung, … jeweils mit „bezahlt von“), *optional* Halter und Verschleißpauschale (€/km).

| | Daniels Auto | Micra (WG-Auto) |
|---|---|---|
| Halter | Daniel | keiner |
| Verschleiß | Pauschale 0,05 €/km an den Halter | keine Pauschale, sondern einzelne Kosten (siehe unten) |
| Steuer/Versicherung | ÷ 12 × Monate, verteilt nach Nutzung | genauso |

**Im Voraus bezahlte Fixkosten** (Steuer, Versicherung): Du trägst die Zahlung einmal ein, mit
Betrag, bezahlt von und Gültigkeitszeitraum (z. B. 01.01.–31.12.). In jedem Abrechnungszeitraum
wird nur der Teil verrechnet, der in diesen Zeitraum fällt, bei einem Quartal also 3/12. Wer
bezahlt hat, bekommt genau diesen Teil gutgeschrieben, die anderen tragen ihn nach Nutzung im
Quartal. Am Ende des Gültigkeitszeitraums ist die Zahlung vollständig verrechnet. Das Programm
zeigt jederzeit, wie viel davon noch offen ist. (So rechnet auch die bisherige Auto-Tabelle:
Jahresbetrag ÷ 12 × 3.)

**Sonstige Fahrzeugkosten** (z. B. Reparatur, Reifen, TÜV, beim Micra statt einer
Verschleißpauschale): Betrag und bezahlt von. Sie werden **wie Tanken nach den gefahrenen km im
Abrechnungszeitraum** verteilt (seit v1.1 ohne eigene Aufteilung; Sonderfälle bei Bedarf als Ausgabe
„aus Spenden erstatten“ eintragen). Personen, die endabgerechnet sind, werden nicht belastet; ihre km fallen
aus der Rechnung. Vor dem Buchen zeigt die Vorschau km und Kostenanteil pro Person.

**Fahrtenbuch:** Datum, km-Stand bei Ende der Fahrt (der Startstand ist automatisch der Endstand
der vorigen Fahrt) und Mitfahrer. Mitfahrer können **Personen oder Kategorien** sein
(Hausprojekt, Hühner, Katzen …). Welche Kategorien bei „Für wen“ angeboten werden, legt der Haken
**„im Fahrtenbuch auswählbar“** unter Anteile → Kategorien fest (gilt für alle Fahrzeuge).
Fahrten werden **in der Reihenfolge des Papier-Fahrtenbuchs** eingetragen: Ist ein km-Stand nicht größer
als der zuletzt eingetragene, lehnt das Programm die Zeile ab, statt sie still einzusortieren (Entscheidung
Daniel, 02.12.2026). Abgerechnet wird je Fahrzeug im eigenen Reiter „Abrechnung“ oder gemeinsam auf der Seite „Auto“.

Die **Kategorie eines Fahrzeugs** ist nur das Etikett der Autoabrechnung (für die Statistik). Bei Ausgaben,
Einnahmen und Anteilen kann sie nicht gewählt werden; Autokosten laufen immer über die Fahrzeugseite.

**Spenden:** Eingegangene Spenden stehen unter *Geldeingänge* (Haken „Spende“), alles, was die Spenden
bezahlen, unter *Ausgaben* (Haken „aus Spenden erstatten“ oder „Spendenkonto (direkt)“, siehe Abschnitt 2).
Die Kategorie ist dort **optional**. Ohne Kategorie zählt der Eintrag in keiner Statistik (intern:
unsichtbarer Platzhalter „(ohne Kategorie)“).

**Beträge** dürfen höchstens 2 Nachkommastellen haben („1.234“ wird abgelehnt, da unklar). Tausender
werden als „1.234,00“ oder „1234“ geschrieben. Nur die Verschleißpauschale darf feiner sein (0,035 €/km).

**Tanken und sonstige Kosten:** wer bezahlt hat und wie viel.

**Rechnung für einen Abrechnungszeitraum:**
```
Kostenpool    = Summe Tanken + Fixkosten pro Jahr ÷ 12 × Anzahl Monate
Preis pro km  = Kostenpool ÷ gefahrene km
km einer Fahrt werden gleichmäßig auf ihre Mitfahrer verteilt
```
- **Person:** `− eigene km × Preis pro km − eigene km × Verschleiß + selbst bezahlte Kosten`
- **Kategorie:** `km × (Preis pro km + Verschleiß)` wird als Ausgabe nach dem Schlüssel dieser
  Kategorie verteilt
- **Wer Kosten bezahlt hat** (Tanken, Fixkosten, sonstige Kosten), bekommt sie gutgeschrieben
- **Halter (falls vorhanden):** bekommt die gesamte Verschleißsumme gutgeschrieben
- **Sonstige Fahrzeugkosten** werden nach ihrer jeweiligen Verteilungsart zusätzlich verteilt
- **Kontrolle:** Die Summe aller Ergebnisse muss genau 0 sein.

Das Ergebnis wird automatisch als Buchungen in den Monat übernommen, in dem der Zeitraum endet.

**Auszug und Auto:** Wer ausgezogen ist, aber noch ein offenes Konto hat, wird in der
Autoabrechnung ganz normal mit seinen km belastet. Wer schon endabgerechnet ist, nicht mehr. Seine
km tragen dann die anderen. Hat jemand bei der Endabrechnung noch nicht abgerechnete Fahrten,
gibt es einen Hinweis. Drei Wege:
- **C (Normalfall):** die Autoabrechnung am Quartalsende abwarten, danach ausgleichen und endabrechnen
- **B:** eine Zwischenabrechnung bis zum Auszugsmonat machen (ein Zeitraum darf jede Länge haben).
  Die Person zahlt dann genau ihre km und die Fixkosten-Monate, in denen sie da war.
- **A:** den Hinweis bewusst übergehen, z. B. bei wenigen km. Die anderen tragen ihren Anteil.

**Quartal ohne Fahrten:** Kosten können dann nicht nach Nutzung verteilt werden. Das Programm
meldet einen Fehler (kommt praktisch nie vor).

---

## 6. Monatsübersicht (Datei zum Weitergeben)

Eine **Excel-Datei** (auf Wunsch zusätzlich als PDF) mit:

**Blatt „Kontostände“** – eine Zeile pro Person, alle sehen alle:

| Person | Stand Vormonat | **Stand aktuell** | Veränderung |
|---|---|---|---|

Darunter stehen der Spendentopf und die Kontrollzahl für das Konto.

**Blatt „Details“ (optional):** eine Zeile pro Person, Spalten: ausgelegt, Kostenanteil je
Kategorie, Zahlungen, Veränderung. Das hilft, wenn jemand fragt, warum sein Stand gesunken ist.

**Ein Blatt pro Person (optional):** wie ein persönlicher Kontoauszug, jede einzelne Ausgabe mit
Gesamtbetrag und eigenem Anteil, dazu die eigenen Auslagen und Zahlungen. Die Zeilen sind direkt
die Posten aus `logik.py`.

**Blatt „Ausgaben“** – alle Ausgaben des Monats (wer, was, Kategorie, Betrag).

**Blatt „Statistik“ (optional, abschaltbar):**
- Ausgaben je Kategorie: dieser Monat, Vormonat und Durchschnitt der letzten 6 Monate,
  jeweils mit Veränderung in %
- Gesamtausgaben im Verlauf
- Hinweis auf auffällige Steigerungen

---

## 7. Technik

- **Python** – die Rechenlogik in einer eigenen, kleinen Datei mit ausführlichen Kommentaren
  auf Deutsch
- **SQLite** – alle Daten in **einer Datei**, die man kopieren und sichern kann
- **Bedienoberfläche im Browser** (Flask). Sie läuft lokal auf einem PC oder später auf eurem
  Server im Heimnetz, ohne Zugriff von außen. Die spätere Handy-App kann dieselbe Logik verwenden.
- **Excel-Export** mit openpyxl

Geplante Ordnerstruktur:
```
wg_kasse/
  logik.py        ← Rechenregeln (das Herzstück, das du prüfst)
  auto.py         ← Autoabrechnung
  datenbank.py    ← Speichern und Laden
  bericht.py      ← Zusammenfassungen (Monatsansicht, Statistik, später Excel-Export)
  app.py          ← Oberfläche
tests/
  test_logik.py   ← Rechenbeispiele, die man von Hand nachrechnen kann
  test_auto.py
```

---

## 8. Nachprüfbarkeit

- Jede Rechenregel aus diesem Plan steht als eigene, kurze Funktion in `logik.py` oder `auto.py`,
  mit dem Namen der Regel als Kommentar.
- **Tests sind Rechenbeispiele**, z. B. „3 Personen, Anteile 100/50/50, Ausgabe 40 € → 20/10/10“.
  Ein Befehl prüft alle Beispiele auf einmal.
- **Vergleich mit dem Bestand:** Ein Monat aus der alten Excel und das Quartal Juli–September aus
  der Autoabrechnung werden nachgerechnet. Es muss dasselbe herauskommen, bis auf die
  Cent-Rundungen.
- **Python-Einführung** Schritt für Schritt anhand dieser Dateien.

---

## 9. Bauphasen

Jede Phase endet damit, dass du prüfst und freigibst.

| Phase | Inhalt | Was du prüfst |
|---|---|---|
| 0 | Python installieren, kurze Einführung | ✔ erledigt |
| 1 | `logik.py` und Tests (noch ohne Oberfläche) | ✔ Rechenbeispiele, Vergleich mit der Excel |
| 2 | Datenbank und Einrichtung (Personen, Kategorien, Anteile, Startsalden) | ✔ erledigt |
| 3 | Auto-Logik `auto.py` und Datenbank-Tabellen dafür | ✔ Rechenbeispiele, Nachrechnung von Juli–September |
| 4a | Oberfläche: Einrichtung, Anteile, Eingabetabellen (wie Excel, ganz oder gar nicht), Übersicht, Abschluss, Kontobuch, Protokoll | ✔ Testmonat durchgespielt |
| 4a+ | Monatsansicht (auch vergangene Monate, Details, Kontoauszüge), Statistik, Stornieren, Monat wieder öffnen | ✔ erledigt |
| 4b | Oberfläche: Bearbeiten/Löschen im offenen Monat, Personen-Seite (Auszug, Endabrechnung, Korrekturen), Aufteilung in Teile, Autoabrechnung mit Vorschau, Vorschau beim Stornieren, Datensicherung | im Browser durchspielen |
| 5 | Exporte: Monatsübersicht und Autoabrechnung als Excel-Datei (inkl. Statistik) | die erzeugten Dateien |
| später | Revolut-Import als Vorschlag, Betrieb auf dem Server, Handy-App | – |

---

## 10. Noch offen

- ~~PDF-Export~~ erledigt 02.12.2026: Monatsbericht und Autoabrechnung als PDF; „Zum Teilen“: Bilder (PNG)
  Kontostände und Anteile (mit Prozent je Kategorie) für die Telegram-Gruppe. Erzeugt ohne Browser mit
  fpdf2 + Pillow, Schrift DejaVu Sans liegt in wg_kasse/schrift. Monatsbericht-PDF in zwei Fassungen (Daniel):
  normal = Kontoauszüge zusammengefasst (Ausgelegtes einzeln, Kostenanteile je Kategorie mit Prozent,
  Auto je Fahrzeug mit eigenen km / Gesamt-km), Personen hintereinander; vollständig = jede Buchung,
  jede Person eigene Seite (Expertendatei). Excel bleibt ausführlich.
- **Weitergabe-Ordner** – ERLEDIGT 02.12.2026: D:\Hausprojekt\CoSpend-Programm (siehe ANLEITUNG.txt dort; Programm-Updates mit programm_aktualisieren.bat). Ursprünglicher Plan (Daniel, 02.12.2026, nächster Schritt nach Umbenennen/Statistik): ein Ordner mit
  allem – eingebettetes Python, Bibliotheken (Flask, openpyxl, fpdf2, Pillow), Programm, start.bat mit
  relativem Pfad statt F:\Python314. Hinweis: Windows-Anwendungssteuerung blockiert manche kompilierte
  Zusatzdateien (z. B. von fontTools) – dort die reine Python-Fassung verwenden (fonttools mit --no-binary).
- ~~**Umbenennen** von Personen, die schon Buchungen haben~~ – ERLEDIGT 02.12.2026: Personen → „Umbenennen…“.
  Name wird überall ersetzt (auch abgeschlossene Monate), Kontostände werden vorher/nachher verglichen,
  das Protokoll bleibt wie es war und bekommt den Eintrag „Person umbenannt“.
- **Später: Revolut-Kontoauszug importieren** (CSV). Idee von Daniel (02.12.2026): Erst landen alle
  Buchungen im Programm, dann ordnet er von Hand zu, was fehlt (z. B. von wem eine Zahlung ist,
  Zahlung/Spende/Einnahme/Übertrag). Offen: wie das Programm Personen am Verwendungszweck oder
  Namen erkennt; Import würde die Abhakliste weitgehend ersetzen.

- **„Wenn alle 100 eintragen würden“** (Daniel, 02.12.2026, als Motivator für Solidarität): je Kategorie Ø Anteil
  (Summe ÷ ALLE aktiven Bewohner, ohne Eintrag = 0), Kosten wenn alle 100 (Ausgaben ÷ Bewohner) statt tatsächlich,
  Mehrkosten für 100er. Ø pro Monat, nur abgeschlossene Monate; Statistik: letzte 6 Monate + ganzer Zeitraum.
  Im Telegram-Bild „Anteile“ immer der LÄNGSTE Zeitraum mit Anmerkung „Durchschnitt seit …“ (Daniel: eine
  Großbestellung soll den Wert nicht verfälschen). ERLEDIGT.
- ~~**Statistik pro Kopf**~~ – ERLEDIGT 02.12.2026 (Statistik-Seite, Excel, PDF; alle Ausgaben zählen, Autos nicht): Ausgaben je Kategorie auch als „Kosten pro voller Anteil“
  (Ausgaben ÷ (Summe aller Anteile ÷ 100)), damit Veränderungen durch Ein- und Auszüge
  nicht wie Preissteigerungen aussehen.

1. **Name des Programms** – ENTSCHIEDEN 02.12.2026: **CoSpend** (Daniel: der Name hat sich eingelebt). Der Ordner wg_kasse/ heißt intern weiter so.

Geklärt:
- Die Kategorien starten mit den bisherigen neun Namen und können jederzeit ergänzt oder inaktiv
  gesetzt werden.
- Micra: siehe Abschnitt 5.
- Startdatum, Startsalden und Startwert des Spendentopfs werden beim Einrichten eingetragen.
- Spender und Zweck sind optional, denn Spenden können auch anonym sein (z. B. von Gästen).
- Auf dem Revolut-Konto gibt es keine Gebühren und Zinsen. Ein Spenden-Unterkonto gibt es seit
  13.12.2026 nicht mehr (siehe oben).
- Fahrzeuge werden unter Auto → „+ Neues Fahrzeug“ angelegt; die Kategorie heißt ohne Angabe „Auto (Name)“.
  Auf der Fahrzeugseite unter „Bearbeiten…“: Name (Kategorie „Auto (Name)“ wandert mit), Halter, Verschleiß
  (gelten ab der nächsten Abrechnung), km-Stand zu Beginn (nur ohne Fahrten), Löschen (nur ohne Einträge).
- Seit v2.2 (Daniel, 03.12.2026) gibt es keine Einrichtung mehr: Startwerte, Personen und Kontrolle
  Startbestand unter Personen, Kategorien unter Anteile, Datensicherung unter „Backup“, Kontobuch als
  eigener Menüpunkt, Monatsberichte und „Zum Teilen“ unter Berichte; „Kasse“ heißt „Aktueller Monat“.
- Was aus Spenden fürs Auto bezahlt wird (z. B. Reifen), kommt unter Spendenausgaben mit der Auto-Kategorie
  (Daniel, 03.12.2026) – nicht auf die Fahrzeugseite; es wird nicht nach km verteilt.
- Fahrtenbuch (Daniel, 02.12.2026): Spalte „km-Stand Anfang“ nur als Anzeige (= Ende der vorigen Fahrt;
  falsch → vorige Fahrt korrigieren). „Mitfahrer“ heißt jetzt **„Für wen“**: für wen die Fahrt war – wer
  nur jemanden fährt, wird nicht eingetragen. Weitere „Für wen“-Spalten per „+“ ganz rechts im
  Tabellenkopf (nicht automatisch; „+“ nur, solange höchstens eine Spalte leer ist; leere Zusatzspalten per „×“ entfernbar), unten in allen Eingabetabellen immer eine leere Zeile (kein „+ Zeile“-Knopf mehr).
  Derselbe Name zweimal in einer Fahrt wird abgelehnt.
- Verschleißpauschale leer oder 0 → gleiche Wirkung (keine Pauschale).

---

## 11. Versionen

Jede Version liegt in einem **eigenen, unabhängigen Ordner** (Daniel, 02.12.2026). Ein älterer Ordner wird
nie verändert. Umzug auf eine neue Version: den Ordner `daten` aus dem alten in den neuen Ordner kopieren;
die neue Version erweitert die Datenbank beim ersten Start selbst (vorher Sicherung „vor-programm-update“).

| Version | Ordner | Inhalt |
|---|---|---|
| 1.0.0 | `CoSpend-Programm` | erste Fassung (Daniels Daten liegen dort) |
| 1.1.0 | `CoSpend-Programm-v1.1.0` | Vorschläge der Mitbewohner: kein Aufteilen mehr; zwei Masken (Ausgaben, Geldeingänge); neueste oben; Einzugsmonat korrigieren; Anteil zurücknehmen; Kategorie umbenennen; Haken „im Fahrtenbuch auswählbar“; Anteile-Spalten gleich breit |
| 2.0.0 | `CoSpend-Programm-v2.0.0` | Schichten (Oberfläche → REST-API mit DTOs → Logik → Datenzugriff), Swagger-Oberfläche, Migrationen mit Schema-Version, Basic-Login, Docker, Doku zum Datenbankschema, Unittests je Schicht |
| 2.1.0 | `CoSpend-Programm-v2.0.0` (dort weiterentwickelt, Wunsch Daniel 02.12.2026) | Masken wieder getrennt: Ausgaben (nur Ausgaben) · Geldeingänge (Zahlung/Einnahme, ohne Spende) · Spendeneinnahmen · Spendenausgaben (Tag immer Pflicht; Migration 5 `ausgaben.datum`) |
| 2.1.1 | `CoSpend-Programm-v2.0.0` | Negative Ausgaben erlaubt (z. B. Pfand): Person belastet, Kategorie-Anteile gutgeschrieben |
| 2.2.0 | `CoSpend-Programm-v2.0.0` | Einrichtung aufgeräumt (neues Menü, Personen/Kategorien/Fahrzeuge dort, wo sie gebraucht werden, „Bearbeiten…“ je Person und Fahrzeug, Backup); Auto-Kategorie bei Spendenausgaben erlaubt |
