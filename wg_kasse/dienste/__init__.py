"""
dienste – Die Logikschicht: jeder Anwendungsfall von CoSpend als eine Funktion.

Schichten (von außen nach innen):
    Oberfläche (ui/)  ->  REST-API (api/)  ->  HIER: Logik (dienste/)  ->  Datenzugriff (datenbank/)
                                                       Rechenregeln: logik.py, auto.py, bericht.py

Jede Funktion bekommt die offene Datenbank-Verbindung 'db' und einfache Werte (meist Text, wie er
eingetippt wurde), prüft und rechnet, und gibt ein DTO aus vertrag/ zurück. Bei einem Problem
gibt es einen Fehler (logik.Fehler) mit einem verständlichen Text – gespeichert wird dann nichts.

Was hier NICHT passiert: HTML, Formulare, JSON, HTTP. Das machen die Schichten darüber.

Die Dateien (jede baut nur auf den vorigen auf; die Gruppen entsprechen denen in api/endpunkte.py):
  eingaben.py     Eingaben lesen: Text aus den Tabellen -> Formulare aus logik.py / auto.py
  hilfen.py       kleine gemeinsame Hilfen (Verbindung, eingerichtet?, Personen- und Kategorielisten)
  status.py       Status und Auswahllisten für die Oberfläche
  eintraege.py    Eingabemasken: anzeigen, eintragen, ändern, löschen, stornieren
  uebersicht.py   Startseite, Monatsabschluss, Sicherung
  anteile.py      Anteile lesen und setzen
  einrichtung.py  Startwerte, Personen/Kategorien/Fahrzeuge anlegen und ändern
  personen.py     Personen: Liste, Auszug, Endabrechnung, Korrekturen
  fahrzeuge.py    Fahrzeuge, Fahrtenbuch, Autoabrechnung, Exporte
  berichte.py     Monatsbericht, Excel/PDF/Bilder, Statistik
  kontobuch.py    Kontobuch (Abhakliste) und Protokoll

Von außen benutzt man immer nur das Paket: `from wg_kasse import dienste as d`, dann `d.uebersicht(db)`.
"""

from wg_kasse.dienste.eingaben import (  # noqa: F401
    auto_eintrag_bauen, datum_lesen, eintrag_bauen, TEIL_TABELLE, FehlerMitFeldern, fuer_wen_felder, MASKEN,
    monat_pruefen, MONATSWEISE, name_pruefen, NichtGefunden, pflicht, StapelFehler,
)
from wg_kasse.dienste.hilfen import (  # noqa: F401
    alle_personen, ausgabe_aufteilung, eingerichtet, fahrzeug_namen, nur_aus_spendentopf, offene_personen,
    sicherungsordner, verbindung, verteil_kategorien, XLSX,
)
from wg_kasse.dienste.status import auswahl, GEBER_VORSCHLAEGE, geber_vorschlaege, status  # noqa: F401
from wg_kasse.dienste.eintraege import (  # noqa: F401
    eintrag_aendern, eintrag_loeschen, eintragen, maske, stornieren, storno_vorschau, TABELLEN_NAMEN,
)
from wg_kasse.dienste.uebersicht import (  # noqa: F401
    monat_abschliessen, monat_wieder_oeffnen, sicherung_erstellen, uebersicht,
)
from wg_kasse.dienste.anteile import anteil_zuruecknehmen, anteile, anteile_setzen  # noqa: F401
from wg_kasse.dienste.einrichtung import (  # noqa: F401
    einrichten, einrichtung, fahrzeug_aendern, fahrzeug_anlegen, fahrzeug_loeschen, kategorie_aendern,
    kategorien_anlegen, personen_anlegen,
)
from wg_kasse.dienste.personen import (  # noqa: F401
    person_aendern, person_auszug, person_auszug_zuruecknehmen, person_endabrechnung, person_loeschen, personen,
)
from wg_kasse.dienste.fahrzeuge import (  # noqa: F401
    alle_abrechnen, alle_export, alle_vorschau, fahrzeug, fahrzeug_abrechnen, fahrzeug_aufheben,
    fahrzeug_eintraege, fahrzeug_eintrag_loeschen, fahrzeug_eintragen, fahrzeug_export, fahrzeug_vorschau,
    fahrzeuge, zeitraum_vorschlag,
)
from wg_kasse.dienste.berichte import bild, monat_excel, monat_pdf, monatsbericht, statistik  # noqa: F401
from wg_kasse.dienste.kontobuch import haken_setzen, kontobuch, protokoll, protokoll_lesbar  # noqa: F401
from wg_kasse.logik import OHNE_KATEGORIE, Fehler  # noqa: F401  (d.Fehler, d.OHNE_KATEGORIE)
