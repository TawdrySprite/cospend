"""
umwandeln.py – DTO <-> JSON und DTO -> JSON-Schema (für OpenAPI/Swagger).

Beträge: in Python ein exakter Bruch (Fraction), in JSON ein Text wie "1234/100" (= 12,34 €) oder "100/3".
"""

import dataclasses
import types
import typing
from datetime import date
from fractions import Fraction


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
