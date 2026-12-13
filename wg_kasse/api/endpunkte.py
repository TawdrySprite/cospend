"""
endpunkte.py – ALLE Endpunkte der REST-API an einer Stelle.

Jede Zeile sagt: Methode, Adresse (nach /api/v1), was hineingeht (Körper als DTO, Abfrage-Parameter),
was herauskommt (DTO oder Datei) und welche Funktion der Logikschicht (dienste.py) arbeitet.
Aus dieser Liste entstehen die Flask-Routen (api/__init__.py) UND die Swagger-Beschreibung (openapi.py).

Namen von Personen und Fahrzeugen stehen in der Adresse (z. B. /personen/Anna/auszug); Kategorien
dürfen einen Schrägstrich enthalten und stehen deshalb immer am Ende der Adresse.
"""

from dataclasses import dataclass, field
from typing import Callable

from wg_kasse import dienste as d
from wg_kasse.vertrag import (
    AendernDTO, AlleVorschauDTO, AnteileDTO, AnteileSetzenDTO, AuswahlDTO, AutoVorschauDTO, BetragDTO,
    EinrichtungDTO, EndabrechnungDTO, ErledigtDTO, FahrzeugAendernDTO, FahrzeugDetailDTO, FahrzeugEintragDTO, FahrzeugUebersichtDTO,
    GrundDTO, HakenDTO, KategorieAendernDTO, KontobuchDTO, MaskeDTO, MonatDTO, MonatsberichtDTO, NeuePersonDTO,
    NeuesFahrzeugDTO, PersonAendernDTO, PersonenDTO, ProtokollDTO, StartwerteDTO, StatistikDTO, StatusDTO,
    StornoAnlegenDTO, StornoVorschauDTO, TabellenEingabeDTO, UebersichtDTO, UebertragDTO, ZeitraumDTO,
)


@dataclass
class Aufruf:
    """Was eine Endpunkt-Funktion bekommt."""
    db: object               # offene Datenbank-Verbindung (nur für die Logikschicht)
    db_pfad: str
    pfad: dict               # Teile der Adresse, z. B. {"name": "Anna"}
    abfrage: dict            # Abfrage-Parameter (?monat=2027-01)
    koerper: object          # der gelesene Körper (DTO) oder None
    version: str = ""

    def a(self, name: str, vorgabe=None):
        """Abfrage-Parameter; fehlt er, die Vorgabe."""
        return self.abfrage.get(name, vorgabe)

    def muss(self, name: str) -> str:
        wert = self.abfrage.get(name)
        if not wert:
            raise d.Fehler(f"Angabe '{name}' fehlt.")
        return wert

    def zahl(self, name: str) -> int:
        wert = self.muss(name)
        if not wert.isdigit():
            raise d.Fehler(f"Angabe '{name}' muss eine Zahl sein.")
        return int(wert)

    def ja(self, name: str) -> bool:
        return self.abfrage.get(name, "") not in ("", "0", "nein", "false")


@dataclass
class Parameter:
    name: str
    beschreibung: str
    pflicht: bool = False


@dataclass
class Endpunkt:
    methode: str
    pfad: str                                   # Flask-Schreibweise, z. B. /personen/<name>/auszug
    name: str                                   # eindeutiger Name (auch operationId in Swagger)
    gruppe: str
    titel: str
    funktion: Callable[[Aufruf], object]
    antwort: object = ErledigtDTO                # DTO-Typ, list[...] oder bytes (= Datei)
    koerper: object = None
    abfrage: list[Parameter] = field(default_factory=list)


MONAT = Parameter("monat", "Monat JJJJ-MM (leer = offener Monat)")
VON, BIS = Parameter("von", "erster Monat JJJJ-MM", True), Parameter("bis", "letzter Monat JJJJ-MM", True)
FORMAT = Parameter("format", "'pdf' für PDF, sonst Excel")
GRUND = Parameter("grund", "Grund (steht im Protokoll)")
BERICHT_TEILE = [Parameter("details", "1 = mit Details"), Parameter("personen", "1 = Kontoauszug je Person"),
                 Parameter("statistik", "1 = mit Statistik")]

E = Endpunkt
ENDPUNKTE = [
    # --- Allgemein ---------------------------------------------------------------------------------
    E("GET", "/status", "status", "Allgemein", "Stand der Kasse: eingerichtet?, offener Monat, Fahrzeuge, Monate",
      lambda a: d.status(a.db, a.version), StatusDTO),
    E("GET", "/auswahl", "auswahl", "Allgemein", "Auswahllisten: Personen, Kategorien, Vorschläge „Von wem“",
      lambda a: d.auswahl(a.db), AuswahlDTO),
    E("GET", "/uebersicht", "uebersicht", "Allgemein", "Aktueller Stand, Revolut-Kontrolle und Checkliste",
      lambda a: d.uebersicht(a.db), UebersichtDTO),
    E("POST", "/sicherungen", "sicherung", "Allgemein", "Sicherungskopie der Datenbank anlegen",
      lambda a: d.sicherung_erstellen(a.db, a.db_pfad, a.a("anlass", "")),
      abfrage=[Parameter("anlass", "kurzer Zusatz im Dateinamen")]),

    # --- Monate ------------------------------------------------------------------------------------
    E("GET", "/monate/<monat>", "monatsbericht", "Monate", "Monatsbericht: Kontostände, Details, Einträge",
      lambda a: d.monatsbericht(a.db, a.pfad["monat"]), MonatsberichtDTO),
    E("POST", "/monate/<monat>/abschluss", "abschliessen", "Monate", "Monat abschließen (danach gesperrt, mit Sicherung)",
      lambda a: d.monat_abschliessen(a.db, a.db_pfad, a.pfad["monat"])),
    E("POST", "/monate/<monat>/wiedereroeffnung", "wieder_oeffnen", "Monate",
      "Zuletzt abgeschlossenen Monat wieder öffnen",
      lambda a: d.monat_wieder_oeffnen(a.db, a.pfad["monat"], a.koerper.grund), koerper=GrundDTO),
    E("GET", "/monate/<monat>/excel", "monat_excel", "Monate", "Monatsübersicht als Excel-Datei",
      lambda a: d.monat_excel(a.db, a.pfad["monat"], a.ja("details"), a.ja("personen"), a.ja("statistik")),
      bytes, abfrage=BERICHT_TEILE),
    E("GET", "/monate/<monat>/pdf", "monat_pdf", "Monate", "Monatsbericht als PDF",
      lambda a: d.monat_pdf(a.db, a.pfad["monat"], a.ja("details"), a.ja("personen"), a.ja("statistik"),
                            a.ja("vollstaendig")),
      bytes, abfrage=BERICHT_TEILE + [Parameter("vollstaendig", "1 = jede Buchung einzeln")]),
    E("GET", "/bilder/<art>", "bild", "Monate", "Bild für die Gruppe (art = kontostaende oder anteile) als PNG",
      lambda a: d.bild(a.db, a.pfad["art"], a.muss("monat")), bytes,
      abfrage=[Parameter("monat", "Monat JJJJ-MM", True), Parameter("download", "1 = als Download")]),

    # --- Einträge ----------------------------------------------------------------------------------
    E("GET", "/masken/<maske>", "maske", "Einträge", "Gespeicherte Einträge einer Maske (ausgaben, geldeingaenge, spendeneinnahmen, spendenausgaben)",
      lambda a: d.maske(a.db, a.pfad["maske"], a.a("monat")), MaskeDTO, abfrage=[MONAT]),
    E("POST", "/masken/<maske>", "eintragen", "Einträge",
      "Eingabetabelle speichern – ganz oder gar nicht (Fehler je Zeile: 422 mit 'zeilen')",
      lambda a: d.eintragen(a.db, a.pfad["maske"], a.koerper.monat, a.koerper.zeilen), koerper=TabellenEingabeDTO),
    E("PUT", "/masken/<maske>/<tabelle>/<int:nr>", "aendern", "Einträge", "Gespeicherten Eintrag ändern",
      lambda a: d.eintrag_aendern(a.db, a.pfad["maske"], a.pfad["tabelle"], a.pfad["nr"], a.koerper.monat,
                                  a.koerper.felder), koerper=AendernDTO),
    E("DELETE", "/eintraege/<tabelle>/<int:nr>", "loeschen", "Einträge", "Eintrag im offenen Monat löschen",
      lambda a: d.eintrag_loeschen(a.db, a.pfad["tabelle"], a.pfad["nr"], a.a("grund", "")), abfrage=[GRUND]),
    E("GET", "/stornos/vorschau", "storno_vorschau", "Einträge", "Was ein Storno bewirken würde (nichts wird gespeichert)",
      lambda a: d.storno_vorschau(a.db, a.muss("tabelle"), a.zahl("nr")), StornoVorschauDTO,
      abfrage=[Parameter("tabelle", "ausgaben, einnahmen, zahlungen, spenden", True),
               Parameter("nr", "Nummer des Eintrags", True)]),
    E("POST", "/stornos", "stornieren", "Einträge", "Eintrag aus einem abgeschlossenen Monat stornieren",
      lambda a: d.stornieren(a.db, a.koerper.tabelle, a.koerper.nr, a.koerper.grund), koerper=StornoAnlegenDTO),

    # --- Anteile -----------------------------------------------------------------------------------
    E("GET", "/anteile", "anteile", "Anteile", "Anteile aller Personen je Kategorie, gültig im Monat",
      lambda a: d.anteile(a.db, a.a("monat")), AnteileDTO, abfrage=[MONAT]),
    E("PUT", "/anteile", "anteile_setzen", "Anteile", "Anteile ab einem Monat setzen (nur Änderungen werden gespeichert)",
      lambda a: d.anteile_setzen(a.db, a.koerper.monat, a.koerper.werte), koerper=AnteileSetzenDTO),
    E("DELETE", "/anteile", "anteil_zuruecknehmen", "Anteile", "Anteil in einem offenen Monat zurücknehmen",
      lambda a: d.anteil_zuruecknehmen(a.db, a.muss("person"), a.muss("kategorie"), a.muss("gueltig_ab")),
      abfrage=[Parameter("person", "Name", True), Parameter("kategorie", "Kategorie", True),
               Parameter("gueltig_ab", "Monat JJJJ-MM", True)]),

    # --- Einrichtung -------------------------------------------------------------------------------
    E("GET", "/einrichtung", "einrichtung", "Einrichtung", "Startwerte, Personen, Kategorien, Fahrzeuge, Sicherungen",
      lambda a: d.einrichtung(a.db, a.db_pfad), EinrichtungDTO),
    E("PUT", "/einrichtung/startwerte", "startwerte", "Einrichtung", "Startmonat und Spendentopf zum Start",
      lambda a: d.einrichten(a.db, a.koerper.startmonat, a.koerper.spendentopf), koerper=StartwerteDTO),
    E("PUT", "/einrichtung/unterkonto-start", "unterkonto_start", "Einrichtung",
      "Bestand des Spenden-Unterkontos zum Start",
      lambda a: d.unterkonto_start_setzen(a.db, a.koerper.betrag), koerper=BetragDTO),
    E("POST", "/personen", "personen_anlegen", "Einrichtung", "Personen anlegen (eingezogen ab dem offenen Monat)",
      lambda a: d.personen_anlegen(a.db, [(p.name, p.startsaldo) for p in a.koerper]), koerper=list[NeuePersonDTO]),
    E("POST", "/kategorien", "kategorien_anlegen", "Einrichtung", "Kategorien anlegen",
      lambda a: d.kategorien_anlegen(a.db, a.koerper), koerper=list[str]),
    E("PATCH", "/kategorien/<path:name>", "kategorie_aendern", "Einrichtung",
      "Kategorie aktiv/inaktiv, im Fahrtenbuch auswählbar, umbenennen",
      lambda a: d.kategorie_aendern(a.db, a.pfad["name"], a.koerper.aktiv, a.koerper.fahrtenbuch, a.koerper.neuer_name),
      koerper=KategorieAendernDTO),
    E("POST", "/fahrzeuge", "fahrzeug_anlegen", "Einrichtung", "Fahrzeug anlegen",
      lambda a: d.fahrzeug_anlegen(a.db, a.koerper.name, a.koerper.km_start, a.koerper.kategorie, a.koerper.halter,
                                   a.koerper.verschleiss), koerper=NeuesFahrzeugDTO),
    E("PATCH", "/fahrzeuge/<name>", "fahrzeug_aendern", "Einrichtung",
      "Fahrzeug bearbeiten: Name (Kategorie „Auto (Name)“ wandert mit), km-Stand zu Beginn, Halter, Verschleiß",
      lambda a: d.fahrzeug_aendern(a.db, a.pfad["name"], a.koerper.name, a.koerper.km_start, a.koerper.halter,
                                   a.koerper.verschleiss), koerper=FahrzeugAendernDTO),
    E("DELETE", "/fahrzeuge/<name>", "fahrzeug_loeschen", "Einrichtung", "Fahrzeug ohne Einträge löschen",
      lambda a: d.fahrzeug_loeschen(a.db, a.pfad["name"])),

    # --- Personen ----------------------------------------------------------------------------------
    E("GET", "/personen", "personen", "Personen", "Alle Personen mit Kontostand und möglichen Aktionen",
      lambda a: d.personen(a.db), PersonenDTO),
    E("PATCH", "/personen/<name>", "person_aendern", "Personen", "Umbenennen, Startsaldo oder Einzugsmonat ändern",
      lambda a: d.person_aendern(a.db, a.pfad["name"], a.koerper.neuer_name, a.koerper.startsaldo,
                                 a.koerper.eingezogen), koerper=PersonAendernDTO),
    E("DELETE", "/personen/<name>", "person_loeschen", "Personen", "Person löschen (nur wenn sie nirgends vorkommt)",
      lambda a: d.person_loeschen(a.db, a.pfad["name"])),
    E("POST", "/personen/<name>/auszug", "auszug", "Personen", "Auszug eintragen (monat = letzter Monat im Haus)",
      lambda a: d.person_auszug(a.db, a.pfad["name"], a.koerper.monat), koerper=MonatDTO),
    E("DELETE", "/personen/<name>/auszug", "auszug_zurueck", "Personen", "Auszug zurücknehmen",
      lambda a: d.person_auszug_zuruecknehmen(a.db, a.pfad["name"])),
    E("POST", "/personen/<name>/endabrechnung", "endabrechnung", "Personen", "Endabrechnung: Konto schließen",
      lambda a: d.person_endabrechnung(a.db, a.pfad["name"], a.koerper.auto_trotzdem), koerper=EndabrechnungDTO),

    # --- Fahrzeuge ---------------------------------------------------------------------------------
    E("GET", "/fahrzeuge", "fahrzeuge", "Fahrzeuge", "Alle Fahrzeuge mit letzter Abrechnung und Vorschlag",
      lambda a: d.fahrzeuge(a.db), list[FahrzeugUebersichtDTO]),
    E("GET", "/fahrzeuge/<name>", "fahrzeug", "Fahrzeuge", "Ein Fahrzeug mit Abrechnungen",
      lambda a: d.fahrzeug(a.db, a.pfad["name"]), FahrzeugDetailDTO),
    E("GET", "/fahrzeuge/<name>/eintraege/<teil>", "fahrzeug_eintraege", "Fahrzeuge",
      "Gespeicherte Einträge (teil = fahrten, tankungen, fixkosten, sonstige), neueste oben",
      lambda a: d.fahrzeug_eintraege(a.db, a.pfad["name"], a.pfad["teil"]), list[FahrzeugEintragDTO]),
    E("POST", "/fahrzeuge/<name>/eintraege/<teil>", "fahrzeug_eintragen", "Fahrzeuge",
      "Fahrzeug-Tabelle speichern – ganz oder gar nicht",
      lambda a: d.fahrzeug_eintragen(a.db, a.pfad["name"], a.pfad["teil"], a.koerper.monat, a.koerper.zeilen),
      koerper=TabellenEingabeDTO),
    E("DELETE", "/fahrzeuge/<name>/eintraege/<tabelle>/<int:nr>", "fahrzeug_eintrag_loeschen", "Fahrzeuge",
      "Noch nicht abgerechneten Eintrag löschen",
      lambda a: d.fahrzeug_eintrag_loeschen(a.db, a.pfad["tabelle"], a.pfad["nr"])),
    E("GET", "/fahrzeuge/<name>/vorschau", "fahrzeug_vorschau", "Fahrzeuge", "Vorschau der Abrechnung (nichts gebucht)",
      lambda a: d.fahrzeug_vorschau(a.db, a.pfad["name"], a.muss("von"), a.muss("bis")), AutoVorschauDTO,
      abfrage=[VON, BIS]),
    E("POST", "/fahrzeuge/<name>/abrechnungen", "fahrzeug_abrechnen", "Fahrzeuge", "Abrechnen und im Monat 'bis' buchen",
      lambda a: d.fahrzeug_abrechnen(a.db, a.pfad["name"], a.koerper.von, a.koerper.bis), koerper=ZeitraumDTO),
    E("DELETE", "/fahrzeuge/<name>/abrechnungen/letzte", "fahrzeug_aufheben", "Fahrzeuge", "Letzte Abrechnung aufheben",
      lambda a: d.fahrzeug_aufheben(a.db, a.pfad["name"], a.a("grund", "")), abfrage=[GRUND]),
    E("GET", "/fahrzeuge/<name>/export", "fahrzeug_export", "Fahrzeuge", "Abrechnung als Excel oder PDF",
      lambda a: d.fahrzeug_export(a.db, a.pfad["name"], a.muss("von"), a.muss("bis"), a.a("format", "")), bytes,
      abfrage=[VON, BIS, FORMAT]),
    E("GET", "/autoabrechnung/vorschau", "alle_vorschau", "Fahrzeuge", "Gemeinsame Abrechnung aller Fahrzeuge: Vorschau",
      lambda a: d.alle_vorschau(a.db, a.muss("von"), a.muss("bis")), AlleVorschauDTO, abfrage=[VON, BIS]),
    E("POST", "/autoabrechnung", "alle_abrechnen", "Fahrzeuge", "Alle Fahrzeuge abrechnen – ganz oder gar nicht",
      lambda a: d.alle_abrechnen(a.db, a.koerper.von, a.koerper.bis), koerper=ZeitraumDTO),
    E("GET", "/autoabrechnung/export", "alle_export", "Fahrzeuge", "Gemeinsame Abrechnung als Excel oder PDF",
      lambda a: d.alle_export(a.db, a.muss("von"), a.muss("bis"), a.a("format", "")), bytes,
      abfrage=[VON, BIS, FORMAT]),

    # --- Berichte ----------------------------------------------------------------------------------
    E("GET", "/statistik", "statistik", "Berichte", "Statistik der letzten 12 Monate",
      lambda a: d.statistik(a.db), StatistikDTO),
    E("GET", "/kontobuch", "kontobuch", "Berichte", "Kontobuch je Revolut-Konto mit Abhakliste",
      lambda a: d.kontobuch(a.db, a.a("konto", "haupt"), a.a("monat")), KontobuchDTO,
      abfrage=[Parameter("konto", "haupt, spenden oder beide"),
               Parameter("monat", "Monat JJJJ-MM; fehlt = offener Monat; leer = alle Monate")]),
    E("PUT", "/kontobuch/haken", "haken", "Berichte", "Zeile im Kontobuch abhaken / Haken entfernen",
      lambda a: d.haken_setzen(a.db, a.koerper.konto, a.koerper.tabelle, a.koerper.nr, a.koerper.an),
      koerper=HakenDTO),
    E("POST", "/uebertraege", "uebertrag", "Berichte", "Übertrag zwischen Hauptkonto und Spenden-Unterkonto",
      lambda a: d.uebertrag_eintragen(a.db, a.koerper.datum, a.koerper.betrag, a.koerper.richtung, a.koerper.notiz),
      koerper=UebertragDTO),
    E("DELETE", "/uebertraege/<int:nr>", "uebertrag_loeschen", "Berichte", "Übertrag löschen",
      lambda a: d.uebertrag_loeschen(a.db, a.pfad["nr"])),
    E("GET", "/protokoll", "protokoll", "Berichte", "Protokoll aller Änderungen, neueste zuerst (höchstens 300)",
      lambda a: d.protokoll(a.db, a.a("aktion", ""), a.a("monat", ""), a.a("suche", "")), ProtokollDTO,
      abfrage=[Parameter("aktion", "nur diese Aktion"), Parameter("monat", "geändert im Monat JJJJ-MM"),
               Parameter("suche", "Text, der vorkommen muss")]),
]
