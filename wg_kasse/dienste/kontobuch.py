"""
kontobuch.py – Das Kontobuch des Revolut-Kontos (mit Abhakliste) und das Protokoll aller Änderungen.
"""

import json
from fractions import Fraction

from wg_kasse import bericht, datenbank as dbm
from wg_kasse.logik import Fehler, kontostaende, SPENDENTOPF
from wg_kasse.anzeige import anzeigen
from wg_kasse.vertrag import ErledigtDTO, KontobuchDTO, KontobuchZeileDTO, ProtokollDTO, ProtokollZeileDTO
from wg_kasse.dienste.eingaben import monat_pruefen
from wg_kasse.dienste.hilfen import _eingerichtet_pruefen


def protokoll_lesbar(json_text: str | None) -> str:
    """Alt/Neu im Protokoll lesbar machen: {"betrag": "1234/100", "person": "Ben"} -> 'Betrag: 12,34 € · Person: Ben'.
    Beträge werden nur für die Anzeige gerundet; in der Datenbank steht weiter der exakte Wert."""
    if not json_text:
        return ""
    try:
        wert = json.loads(json_text)
    except ValueError:
        return json_text
    if not isinstance(wert, dict):
        return str(wert)
    teile = []
    for k, v in wert.items():
        if k == "id" or v in (None, "", "[]"):
            continue
        if k in {"betrag", "startsaldo", "revolut_soll", "rest_an_spendentopf", "kostenpool"} and isinstance(v, str):
            try:
                v = anzeigen(Fraction(v))
            except (ValueError, ZeroDivisionError):
                pass
        elif k == "teile" and isinstance(v, str):
            try:
                v = bericht.teile_kurz(dbm.teile_aus_json(v))
            except (ValueError, KeyError, Fehler):
                pass
        elif k == "mitfahrer" and isinstance(v, str):
            v = v.replace('"', "").strip("[]")
        teile.append(f"{k.replace('_', ' ').capitalize()}: {v}")
    return " · ".join(teile)


def kontobuch(db, monat: str | None) -> KontobuchDTO:
    """monat None = offener Monat, "" = alle Monate."""
    _eingerichtet_pruefen(db)
    offen_ab = dbm.offener_monat(db)
    monat = offen_ab if monat is None else monat
    if monat:
        monat_pruefen(monat)
    start, zeilen = dbm.kontobuch(db, monat or None)
    anfang, alle = dbm.kontobuch(db)                        # so viel muss jetzt auf Revolut liegen
    return KontobuchDTO(
        monat=monat, start=start,
        zeilen=[KontobuchZeileDTO(z["tabelle"], z["nr"], z["datum"].isoformat(), z["wer"], z["art"],
                                  z["betrag"], z["text"], z["saldo"], z["abgehakt"]) for z in zeilen],
        stand=alle[-1]["saldo"] if alle else anfang, spendentopf=kontostaende(dbm.laden(db))[SPENDENTOPF],
        startmonat=dbm.startmonat(db), offen=not monat or monat >= offen_ab)


def haken_setzen(db, tabelle: str, nr: int, an: bool) -> ErledigtDTO:
    dbm.haken_setzen(db, tabelle, nr, an)
    return ErledigtDTO()


def protokoll(db, aktion: str = "", monat: str = "", suche: str = "", hoechstens: int = 300) -> ProtokollDTO:
    alle = list(reversed(dbm.protokoll(db)))
    zeilen = [z for z in alle
              if (not aktion or z["aktion"] == aktion)
              and (not monat or z["zeitpunkt"].startswith(monat))
              and (not suche or suche.lower() in " ".join(str(z[k] or "") for k in
                                                           ("was", "alt", "neu", "grund")).lower())]
    return ProtokollDTO(
        zeilen=[ProtokollZeileDTO(z["zeitpunkt"], z["aktion"], z["was"], protokoll_lesbar(z["alt"]),
                                  protokoll_lesbar(z["neu"]), z["grund"] or "") for z in zeilen[:hoechstens]],
        anzahl=len(zeilen), gesamt=len(alle), aktionen=sorted({z["aktion"] for z in alle}),
        monate=sorted({z["zeitpunkt"][:7] for z in alle}, reverse=True))
