"""
Unittests für den Vertrag (vertrag/): DTO <-> JSON und die Beschreibung für Swagger.
Das Wichtigste: Beträge kommen nach dem Weg über JSON EXAKT gleich an (keine Rundung).
"""

import json
from dataclasses import dataclass, field
from fractions import Fraction

import pytest

from wg_kasse.vertrag import (
    FehlerDTO, KontoZeileDTO, MonatsberichtDTO, PersonZeileDTO, StatistikDTO, aus_json, json_schema, nach_json,
)


def hin_und_zurueck(typ, wert):
    return aus_json(typ, json.loads(json.dumps(nach_json(wert))))


def test_betraege_bleiben_exakt():
    z = KontoZeileDTO("Anna", Fraction(100, 3), Fraction(-1, 7), "x")
    assert nach_json(z) == {"name": "Anna", "vorher": "100/3", "jetzt": "-1/7", "status": "x"}
    assert hin_und_zurueck(KontoZeileDTO, z) == z


def test_verschachtelt_listen_woerterbuecher_und_none():
    @dataclass
    class Innen:
        werte: list[Fraction | None]
        je_monat: dict[str, Fraction]

    @dataclass
    class Aussen:
        innen: list[Innen]
        zeilen: dict[int, str] = field(default_factory=dict)
        optional: Fraction | None = None

    a = Aussen([Innen([Fraction(1, 3), None], {"2027-01": Fraction(5)})], {2: "Zeile 3 falsch"})
    zurueck = hin_und_zurueck(Aussen, a)
    assert zurueck == a
    assert isinstance(zurueck.innen[0].werte[0], Fraction)
    assert list(zurueck.zeilen) == [2]                    # Schlüssel wieder als Zahl


def test_geerbte_felder():
    p = PersonZeileDTO("Ben", Fraction(0), "2027-01", stand=Fraction(-5, 2), km={"Micra": Fraction(120)})
    assert hin_und_zurueck(PersonZeileDTO, p) == p


def test_pflichtfeld_fehlt():
    with pytest.raises(ValueError, match="jetzt: fehlt"):
        aus_json(KontoZeileDTO, {"name": "Anna", "vorher": "0"})


@pytest.mark.parametrize("daten, meldung", [
    ({"name": 5, "vorher": "0", "jetzt": "0"}, "name: str erwartet"),
    ({"name": "A", "vorher": "zwölf", "jetzt": "0"}, "vorher: Fraction erwartet"),
    ({"name": "A", "vorher": "1/0", "jetzt": "0"}, "vorher: Fraction erwartet"),
])
def test_falscher_typ(daten, meldung):
    with pytest.raises(ValueError, match=meldung):
        aus_json(KontoZeileDTO, daten)


def test_unbekannte_felder_werden_ignoriert():
    """Eine neuere API darf Felder dazunehmen, ohne dass ältere Oberflächen brechen."""
    assert aus_json(FehlerDTO, {"fehler": "x", "neu_in_v3": 1}) == FehlerDTO("x")


def test_json_schema_mit_verweisen():
    schemas = {}
    ref = json_schema(MonatsberichtDTO, schemas)
    assert ref == {"$ref": "#/components/schemas/MonatsberichtDTO"}
    m = schemas["MonatsberichtDTO"]
    assert m["properties"]["vorher"] == {"type": "object", "additionalProperties": json_schema(Fraction, {})}
    assert m["properties"]["letzter"]["nullable"] is True
    assert "letzter" in m["required"]
    assert "DetailDTO" in schemas and "PostenDTO" in schemas
    json_schema(StatistikDTO, schemas)
    for name, schema in schemas.items():                 # alle Verweise zeigen auf etwas, das es gibt
        for verweis in _verweise(schema):
            assert verweis.split("/")[-1] in schemas, f"{name} verweist ins Leere: {verweis}"


def _verweise(schema):
    if isinstance(schema, dict):
        for k, v in schema.items():
            if k == "$ref":
                yield v
            else:
                yield from _verweise(v)
    elif isinstance(schema, list):
        for v in schema:
            yield from _verweise(v)
