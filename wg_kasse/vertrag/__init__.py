"""
vertrag – Der Vertrag zwischen Oberfläche und REST-API: die DTOs (Data Transfer Objects).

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

from wg_kasse.logik import DIREKT_VOM_KONTO, SPENDENTOPF  # noqa: F401  (Namen der besonderen Konten)
from wg_kasse.vertrag.dtos import (  # noqa: F401
    AbrechnungDTO, AendernDTO, Alle100TabelleDTO, Alle100ZeileDTO, AlleVorschauDTO, AnteilAenderungDTO,
    AnteileDTO, AnteileSetzenDTO, API_VERSION, AuswahlDTO, AutoBuchungDTO, AutoVorschauDTO, BuchungDTO,
    DetailDTO, EinrichtungDTO, EintragsRefDTO, EndabrechnungDTO, ErledigtDTO, FahrzeugAendernDTO,
    FahrzeugDetailDTO, FahrzeugDTO, FahrzeugEintragDTO, FahrzeugUebersichtDTO, FehlerDTO, GrundDTO, HakenDTO,
    KategorieAendernDTO, KategorieDTO, KontobuchDTO, KontobuchZeileDTO, KontoZeileDTO, MaskeDTO,
    MaskenEintragDTO, MonatDTO, MonatsberichtDTO, NeuePersonDTO, NeuesFahrzeugDTO, PersonAendernDTO, PersonDTO,
    PersonenDTO, PersonZeileDTO, PostenDTO, ProAnteilZeileDTO, ProtokollDTO, ProtokollZeileDTO, SicherungDTO,
    StartwerteDTO, StatistikDTO, StatusDTO, StatZeileDTO, StornoAnlegenDTO, StornoDTO, StornoVorschauDTO,
    TabellenEingabeDTO, UebersichtDTO, ZeitraumDTO,
)
from wg_kasse.vertrag.umwandeln import aus_json, json_schema, nach_json  # noqa: F401
