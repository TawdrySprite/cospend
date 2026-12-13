"""
vertrag.py – Der Vertrag zwischen Oberfläche und REST-API: die DTOs (Data Transfer Objects).

Ein DTO ist ein einfacher Datenbehälter ohne eigene Logik. Er legt fest, WELCHE Felder mit WELCHEM Typ
über die Schnittstelle gehen. Beide Seiten benutzen dieselben Klassen:
  - die API verwandelt ein DTO in JSON          (nach_json)
  - die Oberfläche verwandelt JSON in ein DTO   (aus_json)
  - die Swagger-Beschreibung (OpenAPI) wird aus denselben Klassen erzeugt (json_schema)
So können Oberfläche und API nicht auseinanderlaufen.

Beträge: in Python ein exakter Bruch (Fraction), in JSON ein Text wie "1234/100" (= 12,34 €) oder "100/3".
So geht über die Schnittstelle kein Cent-Bruchteil verloren. Eingaben (z. B. "12,50") schickt die
Oberfläche dagegen als Text, wie sie eingetippt wurden – lesen und prüfen tut sie die Logikschicht.
"""

import dataclasses
import types
import typing
from dataclasses import dataclass, field
from datetime import date
from fractions import Fraction

from wg_kasse.logik import DIREKT_VOM_KONTO, SPENDENTOPF  # noqa: F401  (Namen der besonderen Konten)

API_VERSION = "v1"
KONTEN = {"haupt": "Hauptkonto", "spenden": "Spenden-Unterkonto"}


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
    version: str = ""


@dataclass
class AuswahlDTO:
    """Was in den Auswahllisten der Eingabetabellen steht."""
    offene_personen: list[str]
    alle_personen: list[str]
    verteil_kategorien: list[str]
    fahrtenbuch_kategorien: list[str]
    geber_vorschlaege: list[str]
    fahrzeug_kategorien: list[str] = field(default_factory=list)   # nur bei Spendenausgaben wählbar (seit v2.2)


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
    unterkonto_diff: Fraction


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
    unterkonto_start: Fraction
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


@dataclass
class BetragDTO:
    betrag: str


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
    konto: str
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
    konto: str
    monat: str
    start: Fraction
    zeilen: list[KontobuchZeileDTO]
    soll: Fraction
    ist: Fraction
    startmonat: str
    offen: bool


@dataclass
class HakenDTO:
    konto: str
    tabelle: str
    nr: int
    an: bool


@dataclass
class UebertragDTO:
    """richtung: 'hin' (Hauptkonto -> Spenden-Unterkonto) oder 'zurueck'. betrag ohne Minus, als Text."""
    datum: str
    betrag: str
    richtung: str = "hin"
    notiz: str = ""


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


# =============================================================================
# Umwandeln: DTO <-> JSON   und   DTO -> JSON-Schema (für OpenAPI/Swagger)
# =============================================================================

def nach_json(wert):
    """DTO (oder Liste/Wörterbuch davon) -> Daten, die json.dumps versteht."""
    if dataclasses.is_dataclass(wert) and not isinstance(wert, type):
        return {f.name: nach_json(getattr(wert, f.name)) for f in dataclasses.fields(wert)}
    if isinstance(wert, Fraction):
        return str(wert)
    if isinstance(wert, date):
        return wert.isoformat()
    if isinstance(wert, dict):
        return {str(k): nach_json(v) for k, v in wert.items()}
    if isinstance(wert, (list, tuple, set)):
        return [nach_json(v) for v in wert]
    return wert


def aus_json(typ, daten):
    """JSON-Daten -> Python-Wert des Typs 'typ' (DTO-Klasse, list[...], dict[...], Fraction, …).
    Fehlt ein Pflichtfeld oder passt ein Typ nicht, gibt es einen ValueError mit dem Feldnamen."""
    return _lesen(typ, daten, "")


def _lesen(typ, daten, pfad):
    herkunft, argumente = typing.get_origin(typ), typing.get_args(typ)
    if herkunft in (typing.Union, types.UnionType):
        if daten is None and type(None) in argumente:
            return None
        andere = [a for a in argumente if a is not type(None)]
        return _lesen(andere[0], daten, pfad)
    if daten is None:
        raise ValueError(f"{pfad or 'Wert'}: fehlt")
    if herkunft is list:
        if not isinstance(daten, list):
            raise ValueError(f"{pfad or 'Wert'}: Liste erwartet")
        return [_lesen(argumente[0], d, f"{pfad}[{i}]") for i, d in enumerate(daten)]
    if herkunft is dict:
        if not isinstance(daten, dict):
            raise ValueError(f"{pfad or 'Wert'}: Objekt erwartet")
        schluessel_typ, wert_typ = argumente
        return {_lesen(schluessel_typ, k, pfad): _lesen(wert_typ, v, f"{pfad}.{k}") for k, v in daten.items()}
    if dataclasses.is_dataclass(typ):
        if not isinstance(daten, dict):
            raise ValueError(f"{pfad or typ.__name__}: Objekt erwartet")
        hinweise = typing.get_type_hints(typ)
        werte = {}
        for f in dataclasses.fields(typ):
            if f.name in daten:
                werte[f.name] = _lesen(hinweise[f.name], daten[f.name], f"{pfad}.{f.name}".lstrip("."))
            elif f.default is dataclasses.MISSING and f.default_factory is dataclasses.MISSING:
                raise ValueError(f"{f'{pfad}.{f.name}'.lstrip('.')}: fehlt")
        return typ(**werte)
    try:
        if typ is Fraction:
            return Fraction(daten)
        if typ is int:
            return int(daten)
        if typ is bool:
            if not isinstance(daten, bool):
                raise ValueError
            return daten
        if typ is str:
            if not isinstance(daten, str):
                raise ValueError
            return daten
    except (ValueError, TypeError, ZeroDivisionError):
        raise ValueError(f"{pfad or 'Wert'}: {typ.__name__} erwartet, bekommen {daten!r}") from None
    return daten


def json_schema(typ, schemas: dict) -> dict:
    """JSON-Schema eines Typs; DTO-Klassen landen einmal in 'schemas' und werden per $ref verwiesen."""
    herkunft, argumente = typing.get_origin(typ), typing.get_args(typ)
    if herkunft in (typing.Union, types.UnionType):
        andere = [a for a in argumente if a is not type(None)]
        return {**json_schema(andere[0], schemas), "nullable": True}
    if herkunft is list:
        return {"type": "array", "items": json_schema(argumente[0], schemas)}
    if herkunft is dict:
        return {"type": "object", "additionalProperties": json_schema(argumente[1], schemas)}
    if dataclasses.is_dataclass(typ):
        if typ.__name__ not in schemas:
            schemas[typ.__name__] = {}                     # Platzhalter (gegen Endlosschleifen)
            hinweise = typing.get_type_hints(typ)
            felder = dataclasses.fields(typ)
            schemas[typ.__name__] = {
                "type": "object",
                "description": (typ.__doc__ or "").strip() if typ.__doc__ and not typ.__doc__.startswith(typ.__name__ + "(") else "",
                "properties": {f.name: json_schema(hinweise[f.name], schemas) for f in felder},
                "required": [f.name for f in felder
                             if f.default is dataclasses.MISSING and f.default_factory is dataclasses.MISSING],
            }
        return {"$ref": f"#/components/schemas/{typ.__name__}"}
    if typ is Fraction:
        return {"type": "string", "format": "bruch", "example": "1234/100",
                "description": "exakter Betrag als Bruch (Zähler/Nenner), 1234/100 = 12,34 €"}
    return {str: {"type": "string"}, int: {"type": "integer"}, bool: {"type": "boolean"},
            date: {"type": "string", "format": "date"}}.get(typ, {})
