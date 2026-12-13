"""
dtos.py – Die DTOs: welche Felder mit welchem Typ über die Schnittstelle gehen (eine Klasse je Antwort/Anfrage).
"""

from dataclasses import dataclass, field
from fractions import Fraction

API_VERSION = "v1"                        # steht in jeder API-Adresse: /api/v1/…


# =============================================================================
# Fehler, wie die API sie meldet
# =============================================================================

@dataclass
class FehlerDTO:
    """Antwort bei 4xx: 'fehler' ist der Text für Menschen.
    zeilen: bei Eingabetabellen {Zeilennummer ab 0: Meldung}; felder: falsche Felder (z. B. 'Anna|Einkauf');
    meldungen: mehrere Meldungen einzeln."""
    fehler: str
    zeilen: dict[int, str] = field(default_factory=dict)
    felder: list[str] = field(default_factory=list)
    meldungen: list[str] = field(default_factory=list)


@dataclass
class ErledigtDTO:
    """Antwort auf eine Änderung: was passiert ist (für die Meldung in der Oberfläche)."""
    text: str = ""
    anzahl: int = 0
    datei: str = ""


# =============================================================================
# Allgemein
# =============================================================================

@dataclass
class StatusDTO:
    eingerichtet: bool
    startmonat: str | None = None
    offener_monat: str | None = None
    letzter_abschluss: str | None = None
    fahrzeuge: list[str] = field(default_factory=list)
    monate: list[str] = field(default_factory=list)              # Start bis offener Monat
    monate_mit_naechstem: list[str] = field(default_factory=list)  # … plus einen Monat danach (zum Vorausplanen)


@dataclass
class AuswahlDTO:
    """Was in den Auswahllisten der Eingabetabellen steht."""
    offene_personen: list[str]
    alle_personen: list[str]
    verteil_kategorien: list[str]
    fahrtenbuch_kategorien: list[str]
    geber_vorschlaege: list[str]
    fahrzeug_kategorien: list[str] = field(default_factory=list)   # nur bei Spendenausgaben wählbar


@dataclass
class EintragsRefDTO:
    tabelle: str
    nr: int


# =============================================================================
# Übersicht und Abschluss
# =============================================================================

@dataclass
class KontoZeileDTO:
    name: str
    vorher: Fraction
    jetzt: Fraction
    status: str = ""


@dataclass
class UebersichtDTO:
    personen: list[KontoZeileDTO]
    letzter: str | None
    topf_vorher: Fraction
    topf_jetzt: Fraction
    revolut: Fraction
    kontrollfehler: str | None
    anzahl: dict[str, int]
    auto_faellig: list[str]
    endabrechnung_moeglich: list[str]
    offene_haken: int


# =============================================================================
# Eingabemasken (Ausgaben, Geldeingänge)
# =============================================================================

@dataclass
class TabellenEingabeDTO:
    """Eine Eingabetabelle: jede Zeile ist {Feldname: eingetippter Text}. Leere Zeilen werden übersprungen.
    Fehler kommen als FehlerDTO.zeilen mit der Nummer der Zeile in DIESER Liste zurück."""
    monat: str
    zeilen: list[dict[str, str]]


@dataclass
class AendernDTO:
    monat: str
    felder: dict[str, str]


@dataclass
class MaskenEintragDTO:
    """Ein gespeicherter Eintrag, so wie ihn die Maske zeigt. tabelle = wo er gespeichert ist
    (ausgaben, spenden, zahlungen, einnahmen) – nur zusammen mit id eindeutig."""
    id: int
    tabelle: str
    betrag: Fraction
    wer: str = ""
    kategorie: str = ""
    datum: str = ""
    kommentar: str = ""
    von: str = ""
    notiz: str = ""
    spender: str = ""
    zweck: str = ""


@dataclass
class MaskeDTO:
    maske: str
    monat: str
    offen: bool
    eintraege: list[MaskenEintragDTO]
    summe: Fraction
    stornierte: list[EintragsRefDTO]


# =============================================================================
# Anteile
# =============================================================================

@dataclass
class AnteilAenderungDTO:
    person: str
    kategorie: str
    gueltig_ab: str
    wert: int
    davor: int | None = None


@dataclass
class AnteileDTO:
    monat: str
    monate: list[str]
    personen: list[str]
    kategorien: list[str]
    aktuell: dict[str, dict[str, int]]          # {Kategorie: {Person: Anteil}}
    offene_aenderungen: list[AnteilAenderungDTO]


@dataclass
class AnteileSetzenDTO:
    """werte: {"Person|Kategorie": "eingetippter Wert"}; gespeichert werden nur Änderungen."""
    monat: str
    werte: dict[str, str]


# =============================================================================
# Einrichtung und Personen
# =============================================================================

@dataclass
class PersonDTO:
    name: str
    startsaldo: Fraction
    eingezogen: str
    ausgezogen: str | None = None
    endabgerechnet: str | None = None


@dataclass
class PersonZeileDTO(PersonDTO):
    stand: Fraction = Fraction(0)
    km: dict[str, Fraction] = field(default_factory=dict)       # noch nicht abgerechnete km je Fahrzeug
    loeschbar: bool = False
    endabrechnung_moeglich: bool = False


@dataclass
class PersonenDTO:
    personen: list[PersonZeileDTO]
    offen_ab: str
    auszugsmonate: list[str]
    einzugsmonate: list[str]
    vor_erstem_abschluss: bool


@dataclass
class KategorieDTO:
    name: str
    aktiv: bool
    fahrtenbuch: bool
    fahrzeug: bool


@dataclass
class FahrzeugDTO:
    name: str
    kategorie: str
    km_start: int
    halter: str | None = None
    verschleiss_pro_km: Fraction | None = None
    loeschbar: bool = False


@dataclass
class SicherungDTO:
    name: str
    kb: int


@dataclass
class EinrichtungDTO:
    startmonat: str | None
    spendentopf: Fraction
    abgeschlossen: bool
    personen: list[PersonDTO]
    kategorien: list[KategorieDTO]
    fahrzeuge: list[FahrzeugDTO]
    start_summe: Fraction
    db_pfad: str
    sicherungsordner: str
    sicherungen: list[SicherungDTO]


@dataclass
class StartwerteDTO:
    startmonat: str
    spendentopf: str = "0"


@dataclass
class NeuePersonDTO:
    name: str
    startsaldo: str = ""


@dataclass
class NeuesFahrzeugDTO:
    name: str
    km_start: str
    kategorie: str = ""
    halter: str = ""
    verschleiss: str = ""


@dataclass
class FahrzeugAendernDTO:
    """Die gewünschten Werte (alle Felder; was gleich bleibt, wird nicht geändert).
    halter/verschleiss leer = keiner; die Kategorie wandert beim Umbenennen automatisch mit."""
    name: str
    km_start: str
    halter: str = ""
    verschleiss: str = ""


@dataclass
class KategorieAendernDTO:
    aktiv: bool | None = None
    fahrtenbuch: bool | None = None
    neuer_name: str | None = None


@dataclass
class PersonAendernDTO:
    """Genau eines der Felder setzen."""
    neuer_name: str | None = None
    startsaldo: str | None = None
    eingezogen: str | None = None


@dataclass
class MonatDTO:
    monat: str


@dataclass
class GrundDTO:
    grund: str = ""


@dataclass
class EndabrechnungDTO:
    auto_trotzdem: bool = False


# =============================================================================
# Monatsbericht, Storno
# =============================================================================

@dataclass
class DetailDTO:
    ausgelegt: Fraction
    kategorien: dict[str, Fraction]
    zahlungen: Fraction
    sonstiges: Fraction
    summe: Fraction


@dataclass
class BuchungDTO:
    """Ein Eintrag im Monatsbericht (Felder je nach Tabelle gefüllt)."""
    id: int
    betrag: Fraction
    datum: str = ""
    monat: str = ""
    ausgelegt_von: str = ""
    person: str = ""
    spender: str = ""
    von: str = ""
    kategorie: str = ""
    kommentar: str = ""
    notiz: str = ""
    zweck: str = ""
    # nur bei Ausgaben: wer die Kosten trägt („alle nach Anteilen“, „Spende – Spendentopf erstattet“, „… nach km“)
    aufteilung: str = ""
    spende: bool = False                  # True = der Spendentopf trägt die ganze Ausgabe (Spendenausgabe)


@dataclass
class StornoDTO:
    id: int
    tabelle: str
    eintrag: int
    grund: str
    monat: str
    datum: str


@dataclass
class PostenDTO:
    art: str
    kategorie: str
    text: str
    betrag: Fraction


@dataclass
class MonatsberichtDTO:
    monat: str
    offen: bool
    letzter: str | None
    personen: list[str]
    vorher: dict[str, Fraction]
    nachher: dict[str, Fraction]
    details: dict[str, DetailDTO]
    kategorien: list[str]
    eintraege: dict[str, list[BuchungDTO]]
    stornos: list[StornoDTO]
    stornierte: list[EintragsRefDTO]
    kontoauszuege: dict[str, list[PostenDTO]]


@dataclass
class StornoVorschauDTO:
    tabelle: str
    nr: int
    alt: dict[str, str]
    wirkung: dict[str, Fraction]
    offener_monat: str


@dataclass
class StornoAnlegenDTO:
    tabelle: str
    nr: int
    grund: str


# =============================================================================
# Statistik, Kontobuch, Protokoll
# =============================================================================

@dataclass
class StatZeileDTO:
    name: str
    werte: list[Fraction]
    schnitt: Fraction
    aenderung: Fraction | None
    auffaellig: bool


@dataclass
class ProAnteilZeileDTO:
    name: str
    werte: list[Fraction | None]
    koepfe: list[Fraction | None]
    schnitt: Fraction | None
    aenderung: Fraction | None
    auffaellig: bool


@dataclass
class Alle100ZeileDTO:
    anteil: Fraction | None
    tatsaechlich: Fraction
    wenn_alle: Fraction
    mehr: Fraction
    prozent: Fraction | None
    monate: int | None


@dataclass
class Alle100TabelleDTO:
    titel: str
    tabelle: dict[str, Alle100ZeileDTO]


@dataclass
class StatistikDTO:
    anzeige: list[str]
    offen_ab: str
    bezug: str
    zeilen: list[StatZeileDTO]
    gesamt: StatZeileDTO
    staende: dict[str, dict[str, Fraction]]
    konten: list[str]
    pro_anteil: list[ProAnteilZeileDTO]
    alle_100: list[Alle100TabelleDTO]


@dataclass
class KontobuchZeileDTO:
    tabelle: str
    nr: int
    datum: str
    wer: str
    art: str
    betrag: Fraction
    text: str
    saldo: Fraction
    abgehakt: bool


@dataclass
class KontobuchDTO:
    monat: str
    start: Fraction
    zeilen: list[KontobuchZeileDTO]
    stand: Fraction                  # Soll-Kontostand auf Revolut jetzt (alle Buchungen)
    spendentopf: Fraction            # davon Spendengeld – nur eine Zahl, kein eigenes Konto
    startmonat: str
    offen: bool


@dataclass
class HakenDTO:
    tabelle: str
    nr: int
    an: bool


@dataclass
class ProtokollZeileDTO:
    zeitpunkt: str
    aktion: str
    was: str
    alt: str
    neu: str
    grund: str


@dataclass
class ProtokollDTO:
    zeilen: list[ProtokollZeileDTO]
    anzahl: int
    gesamt: int
    aktionen: list[str]
    monate: list[str]


# =============================================================================
# Fahrzeuge
# =============================================================================

@dataclass
class FahrzeugUebersichtDTO:
    name: str
    letzte_bis: str | None
    vorschlag_von: str
    vorschlag_bis: str


@dataclass
class AutoBuchungDTO:
    kommentar: str
    ausgelegt_von: str
    betrag: Fraction


@dataclass
class AutoVorschauDTO:
    von: str
    bis: str
    km: dict[str, Fraction]
    gesamt_km: Fraction
    kostenpool: Fraction
    preis_pro_km: Fraction
    verschleiss: Fraction
    ausgaben: list[AutoBuchungDTO]
    wirkung: dict[str, Fraction]


@dataclass
class AlleVorschauDTO:
    von: str
    bis: str
    ergebnisse: dict[str, AutoVorschauDTO]
    fehler: dict[str, str]
    gesamt: dict[str, Fraction]


@dataclass
class AbrechnungDTO:
    id: int
    von: str
    bis: str
    erstellt_am: str


@dataclass
class FahrzeugDetailDTO:
    fz: FahrzeugDTO
    abgerechnet_bis: str
    vorschlag_von: str
    vorschlag_bis: str
    letzter_km: int
    abrechnungen: list[AbrechnungDTO]
    fahrtenbuch_fehler: str | None = None


@dataclass
class FahrzeugEintragDTO:
    """Ein gespeicherter Eintrag einer Fahrzeugseite (Felder je nach Teil gefüllt)."""
    id: int
    loeschbar: bool
    datum: str = ""
    betrag: Fraction | None = None
    bezahlt_von: str = ""
    kommentar: str = ""
    bezeichnung: str = ""
    gueltig_von: str = ""
    gueltig_bis: str = ""
    rest: Fraction | None = None              # Fixkosten: noch nicht verrechnet
    km_anfang: int | None = None              # Fahrten
    km_ende: int | None = None
    gefahren: int | None = None
    mitfahrer: list[str] = field(default_factory=list)


@dataclass
class ZeitraumDTO:
    von: str
    bis: str
