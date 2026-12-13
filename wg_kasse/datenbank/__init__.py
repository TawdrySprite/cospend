"""
datenbank – Speichern und Laden von CoSpend.

Alle Daten liegen in EINER Datei (SQLite-Datenbank, z. B. 'wg_kasse.db').
Diese Datei kann man kopieren, sichern und weitergeben.

Hier wird NICHTS berechnet. Dieses Paket speichert die Formulare aus logik.py
und lädt sie wieder. Zusätzlich schützt es drei Regeln:
  1. Abgeschlossene Monate können nicht mehr verändert werden.
  2. Jede Änderung wird im Protokoll festgehalten (wann, was, alt, neu, Grund).
  3. Namen und Kategorien müssen existieren – Tippfehler werden abgelehnt.

Die Dateien (jede baut nur auf den vorigen auf):
  basis.py       Öffnen, Schreiben, Protokoll, Einstellungen, offener Monat, Sicherung
  laden.py       aus der Datenbank wird ein Kassenbuch für logik.py (und Teile <-> JSON-Text)
  pruefen.py     gemeinsame Prüfungen (Person/Kategorie vorhanden, Konten offen, Probe-Rechnung)
  abschluss.py   Monat abschließen / wieder öffnen
  eintraege.py   Ausgaben, Einnahmen, Zahlungen, Spenden, Stornos
  kontobuch.py   die Bewegungen auf dem Revolut-Konto, Abhakliste
  fahrzeuge.py   Fahrzeuge, Fahrtenbuch, Autoabrechnung
  personen.py    Personen: anlegen, Einzug/Auszug, Endabrechnung, umbenennen, löschen
  kategorien.py  Kategorien: anlegen, aktiv/inaktiv, umbenennen
  anteile.py     Anteile je Person und Kategorie

Von außen benutzt man immer nur das Paket: `from wg_kasse import datenbank as dbm`, dann `dbm.laden(db)`.

Kleines SQL-Wörterbuch (SQL ist die Sprache, mit der man Datenbanken anspricht):
  CREATE TABLE  = Tabelle anlegen       INSERT INTO = Zeile hinzufügen
  SELECT        = Zeilen lesen          UPDATE      = Zeile ändern
  DELETE        = Zeile löschen         WHERE       = "nur die Zeilen, bei denen …"
  Ein '?' im SQL ist ein Platzhalter. Der Wert wird sicher von Python eingesetzt.

Beträge werden als exakter Bruch-Text gespeichert, z. B. '100/3' oder '1234/100'.
Datum als 'JJJJ-MM-TT', Monat als 'JJJJ-MM'. Das Schema (welche Tabellen und Spalten es gibt) steht in
migrationen.py: jede Änderung ist dort eine nummerierte Migration. Beschreibung aller Tabellen: docs/DATENBANK.md
"""

from wg_kasse.datenbank.basis import (  # noqa: F401
    einrichten, einstellung, EINTRAGS_TABELLEN, letzter_abschluss, oeffnen, offener_monat, protokoll,
    pruefe_offen, schreiben, sicherung_erstellen, startmonat,
)
from wg_kasse.datenbank.laden import laden, teile_aus_json, teile_zu_json  # noqa: F401
from wg_kasse.datenbank.abschluss import monat_abschliessen, monat_wieder_oeffnen  # noqa: F401
from wg_kasse.datenbank.eintraege import (  # noqa: F401
    ausgabe_eintragen, einnahme_eintragen, eintraege_im_monat, eintrag_aendern, eintrag_loeschen,
    eintrags_reihenfolge, LISTE_FUER, spende_eintragen, stapel_eintragen, StapelFehler, stornierte,
    storno_eintragen, storno_vorschau, zahlung_eintragen,
)
from wg_kasse.datenbank.kontobuch import haken_setzen, kontobuch, offene_haken  # noqa: F401
from wg_kasse.datenbank.fahrzeuge import (  # noqa: F401
    auto_abrechnen, auto_abrechnen_mehrere, auto_abrechnung_aufheben, auto_daten, auto_eintraege,
    auto_eintrag_loeschen, auto_stapel_eintragen, AUTO_TABELLEN, auto_vorschau, auto_zeitraum_pruefen,
    fahrt_eintragen, fahrzeug_aendern, fahrzeug_anlegen, fahrzeug_entfernen, fahrzeug_kategorien_liste,
    fahrzeug_loeschbar, FAHRZEUG_TABELLEN, fixkosten_eintragen, letzte_autoabrechnung,
    sonstige_kosten_eintragen, tankung_eintragen,
)
from wg_kasse.datenbank.personen import (  # noqa: F401
    nicht_abgerechnete_km, person_anlegen, person_auszug, person_auszug_zuruecknehmen, person_einzug_aendern,
    person_endabrechnung, person_loeschen, person_startsaldo_aendern, person_umbenennen, person_verwendet,
    personen_anlegen,
)
from wg_kasse.datenbank.kategorien import (  # noqa: F401
    aktive_kategorien, fahrtenbuch_kategorien, kategorie_aktiv_setzen, kategorie_anlegen,
    kategorie_fahrtenbuch_setzen, kategorie_umbenennen, kategorien_anlegen,
)
from wg_kasse.datenbank.anteile import (  # noqa: F401
    anteil_loeschen, anteil_setzen, anteile_in_offenen_monaten, anteile_setzen,
)
from wg_kasse.logik import OHNE_KATEGORIE  # noqa: F401  (wird über dbm.OHNE_KATEGORIE benutzt)
