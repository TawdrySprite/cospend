# CoSpend – das Datenbankschema (mit Begründungen)

Alle Daten liegen in **einer SQLite-Datei** (`daten/wg_kasse.db`).
**Warum SQLite?** Eine einzige Datei lässt sich kopieren und sichern. Man braucht keinen Datenbank-Server,
und Python bringt SQLite schon mit.

Aktuell: **Schema-Version 6**. Wie das Schema entstanden ist, steht in `wg_kasse/migrationen.py`.
Wie man es ändert, steht in [SCHEMA_AENDERN.md](SCHEMA_AENDERN.md).

## Grundsätze (gelten für alle Tabellen)

| Grundsatz | Warum |
|---|---|
| **Beträge als Bruch-Text** (`TEXT`, z. B. `'1234/100'`, `'100/3'`) | Fließkommazahlen (`REAL`) runden schon beim Speichern: 0,1 + 0,2 ≠ 0,3. Bei geteilten Kosten entstehen Drittel und Siebtel. Ein Bruch speichert sie exakt. So bleibt die Summe aller Konten auf den Cent gleich dem Revolut-Stand. |
| **Datum als `'JJJJ-MM-TT'`, Monat als `'JJJJ-MM'`** | Diese Texte sortieren und vergleichen sich richtig (`'2027-01' < '2027-02'`), und man kann sie ohne Umrechnung lesen. |
| **Namen als Schlüssel** (Person, Kategorie, Fahrzeug) statt Nummern | Man kann die Datei ohne Programm lesen und sie sich in einer WG gut merken. Umbenennen ändert den Namen überall in **einer** Transaktion (`person_umbenennen`, `kategorie_umbenennen`). |
| **`REFERENCES`** (Fremdschlüssel) mit `PRAGMA foreign_keys = ON` | Tippfehler in Namen werden abgelehnt, und eine Person mit Einträgen lässt sich nicht löschen. |
| **Nichts wird überschrieben, was abgeschlossen ist** | Abgeschlossene Monate sind gesperrt; Korrekturen laufen über Stornos im offenen Monat. Das prüft der Datenzugriff (`wg_kasse/datenbank/`), nicht die Datenbank selbst. |
| **Jede Änderung im Protokoll** (Tabelle `protokoll`) | Damit man nachvollziehen kann, wer wann was geändert hat (Kassenprüfung). |
| **Berechnetes wird NICHT gespeichert** (Kontostände, Anteile in €) | Die Kontostände werden aus den Einträgen immer neu berechnet. So kann eine gespeicherte Summe nie veralten oder falsch sein. |

## Die Tabellen

### Einstellungen und Abschlüsse

**`einstellungen`**: Werte, die es nur einmal gibt (Schlüssel → Wert).

| Schlüssel | Bedeutung |
|---|---|
| `startmonat` | erster Monat der Kasse (`JJJJ-MM`); ohne ihn gilt die Kasse als „nicht eingerichtet“ |
| `spendentopf_start` | Spendentopf zum Start (Bruch-Text) |

*Warum eine Schlüssel-Wert-Tabelle?* Für einzelne Werte braucht man keine eigene Tabelle. Ein neuer Wert
braucht deshalb auch keine Schemaänderung.

**`monatsabschluesse`**: `monat` (Schlüssel), `abgeschlossen_am`. Der **offene Monat** ist der Monat nach dem
letzten Abschluss, ohne Abschluss der Startmonat. *Warum eine Zeile je Monat?* So sieht man, wann abgeschlossen
wurde, und das Wieder-Öffnen löscht genau eine Zeile.

### Personen, Kategorien, Anteile

**`personen`**

| Spalte | Bedeutung | Warum so |
|---|---|---|
| `name` | Schlüssel | siehe Grundsätze |
| `startsaldo` | Kontostand zum Start (Bruch-Text, + = Guthaben) | Übernahme aus der alten Abrechnung |
| `eingezogen` | erster Monat im Haus | ab dann zählen die Anteile |
| `ausgezogen` | letzter Monat im Haus, sonst `NULL` | Auszug in **zwei** Schritten: Auszug (zählt ab dem Folgemonat nicht mehr mit) … |
| `endabgerechnet` | Monat der Endabrechnung, sonst `NULL` | … und Endabrechnung (Konto geschlossen), erst wenn alles abgerechnet ist |

**`kategorien`**

| Spalte | Bedeutung | Warum so |
|---|---|---|
| `name` | Schlüssel | |
| `aktiv` | 1/0 | Inaktive Kategorien verschwinden aus den Auswahllisten. Alte Einträge brauchen sie aber weiter, deshalb wird nichts gelöscht. |
| `fahrtenbuch` | 1/0 (Migration 4) | ob die Kategorie im Fahrtenbuch bei „Für wen“ auswählbar ist (gilt für alle Fahrzeuge) |

Die Kategorie **„(ohne Kategorie)“** ist ein unsichtbarer Platzhalter (Migration 3). Sie gilt für Ausgaben,
die „aus Spenden erstattet“ werden, wenn keine Kategorie gewählt ist. *Warum?* `ausgaben.kategorie` ist Pflicht
(`NOT NULL`), und so muss man diese Regel nicht aufweichen.

**`anteile`**: `person`, `kategorie`, `wert` (0–100), `gueltig_ab` (Monat); Schlüssel: alle drei außer `wert`.
*Warum `gueltig_ab` statt Überschreiben?* Ein Anteil gilt ab einem Monat, **nie rückwirkend**. Für jeden
früheren Monat lässt sich so genau nachrechnen, welcher Anteil damals galt. Es gilt immer der neueste Eintrag,
der nicht nach dem Monat beginnt.

### Einträge (das, was gebucht wird)

**`ausgaben`**: jemand hat etwas für die WG bezahlt.

| Spalte | Bedeutung |
|---|---|
| `id` | Nummer |
| `monat` | Buchungsmonat (Ausgaben haben **kein** Tagesdatum: es zählt der Monat, in dem sie eingetragen werden) |
| `betrag` | Bruch-Text |
| `ausgelegt_von` | Person, die es bekommt |
| `kategorie` | wonach verteilt wird |
| `teile` | Verteilung als JSON. `'[]'` = Normalfall (nach dem Schlüssel der Kategorie); `[{"art":"spendentopf","prozent":"100"}]` = Spendenausgabe, die einer Person erstattet wird; die Autoabrechnung schreibt `[{"art":"gewichte","werte":{…}}]` (nach km). **Nur vom Programm gesetzt.** |
| `kommentar` | Text |
| `datum` | Tag (`JJJJ-MM-TT`), **nur bei Spendenausgaben** (Pflicht in der Maske), sonst `NULL` (Migration 5). *Warum nur dort?* Normale Ausgaben werden nach dem Monat abgerechnet und brauchen keinen Tag. Bei Spendenausgaben ist der Tag Pflicht, genau wie bei Auszahlungen direkt vom Revolut-Konto, damit man sie im Kontoauszug findet. Der Tag geht nicht in die Rechnung ein. |

In der Oberfläche stehen Ausgaben mit `teile` = 100 % Spendentopf unter **Spendenausgaben**, alle anderen
unter **Ausgaben**.

*Warum JSON in `teile`?* Die Verteilung hat je nach Art verschiedene Felder. Eine eigene Tabelle dafür wäre
für drei seltene Fälle zu viel Aufwand.

**`einnahmen`**: Geld von außen (GmbH, Verein …), gutgeschrieben nach dem Schlüssel der Kategorie:
`id, datum, betrag, kategorie, von, teile (immer `'[]'`), kommentar`.
**`zahlungen`**: eine Person zahlt ein (+) oder bekommt ausgezahlt (−): `id, person, datum, betrag, notiz`.
**`spenden`**: `id, datum, betrag, spender, zweck, kategorie`. Ein **Plus** ist eine eingegangene Spende (in den
Spendentopf). Ein **Minus** heißt „direkt vom Revolut-Konto bezahlt“ (aus dem Spendentopf). Nur dann gibt es eine `kategorie`
(Migration 2), die für die Statistik zählt.

*Warum haben Einnahmen, Zahlungen und Spenden ein **Datum**, Ausgaben aber nur einen Monat?* Die ersten drei
laufen über das Revolut-Konto und stehen im Kontobuch. Dort müssen sie mit dem Kontoauszug zusammenpassen.

**`umbuchungen`**: `id, monat, von_konto, an_konto, betrag, text`. Der **Rundungsausgleich** bei der
Endabrechnung: Bleibt bei einer Person ein Bruchteil eines Cents übrig, wird er mit dem Spendentopf verrechnet,
damit ihr Konto auf genau 0 steht. Anders entstehen keine Umbuchungen; in der Oberfläche trägt man sie nicht
ein. In den Details des Monatsberichts zählen sie unter „Sonstiges“.
**`stornos`**: `id, monat (offener Monat), datum, tabelle, eintrag, grund`, `UNIQUE(tabelle, eintrag)`.
*Warum Storno statt Löschen?* Abgeschlossene Monate bleiben unverändert. Der Storno macht den Eintrag im offenen
Monat **exakt** rückgängig, mit den Anteilen von damals. Jeder Eintrag lässt sich nur einmal stornieren.

### Revolut-Kontobuch

Es gibt **ein** Revolut-Konto; der Spendentopf ist nur der Teil des Kontostands, der Spendengeld ist.
**`kontobuch_haken`**: `tabelle, nr, datum, betrag`. Eine Kontobuch-Zeile ist durch `tabelle` + `nr` eindeutig. „Diese Zeile stimmt mit dem Auszug.“ *Warum werden
Datum und Betrag mitgespeichert?* Ändert sich die Zeile später, passt der Haken nicht mehr und gilt als offen.
So hakt man nichts ab, was man nicht wirklich verglichen hat.

### Fahrzeuge

**`fahrzeuge`**: `name, kategorie, km_start, halter, verschleiss_pro_km`. **`fahrten`**: `id, fahrzeug, datum
(1. des Monats), km_ende, mitfahrer (JSON-Liste)`.
*Warum nur der km-Stand am Ende?* Der Anfang ist immer das Ende der vorigen Fahrt. Würde man beide speichern,
könnten sie sich widersprechen.
**`tankungen`**: `id, fahrzeug, datum, betrag, bezahlt_von, kommentar`.
**`fixkosten`**: `id, fahrzeug, bezeichnung, betrag, bezahlt_von, gueltig_von, gueltig_bis`. Einmal im Voraus
bezahlt; jede Abrechnung verrechnet den Teil, der in ihren Zeitraum fällt.
**`sonstige_fahrzeugkosten`**: `id, fahrzeug, datum, betrag, bezahlt_von, bezeichnung, teile (immer `'[]'`)`.
**`auto_abrechnungen`**: `id, fahrzeug, von, bis, ausgaben (JSON-Liste der erzeugten Ausgaben-Nummern),
erstellt_am`. Die Abrechnung erzeugt normale Ausgaben im Monat `bis`. Über die Nummern lässt sie sich
wieder aufheben.

### Verwaltung

**`protokoll`**: `id, zeitpunkt, aktion, was, alt (JSON), neu (JSON), grund`. Hier wird nur angefügt, nie
geändert.
**`schema_version`**: `nummer, beschreibung, ausgefuehrt_am`. Welche Migrationen in dieser Datei schon
gelaufen sind. Siehe [SCHEMA_AENDERN.md](SCHEMA_AENDERN.md).

## Migrationen bisher

| Nr. | Was |
|---|---|
| 1 | Grundschema |
| 2 | `spenden.kategorie` |
| 3 | Platzhalter-Kategorie „(ohne Kategorie)“ |
| 4 | `kategorien.fahrtenbuch` |
| 5 | `ausgaben.datum` (Tag bei Spendenausgaben) |
| 6 | kein Spenden-Unterkonto mehr: Tabelle `uebertraege`, Einstellung `unterkonto_start` und Spalte `kontobuch_haken.konto` entfernt |

Wann welche Migration dazukam, steht in der Git-Historie.
