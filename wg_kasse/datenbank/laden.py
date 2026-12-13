"""
laden.py – Aus der Datenbank wird ein Kassenbuch (die Datenklassen aus logik.py), mit dem gerechnet wird.
Dazu: Verteilungen („Teile“) als JSON-Text speichern und wieder lesen.
"""

import json
from datetime import date
from fractions import Fraction

from wg_kasse.logik import (
    Anteil, Ausgabe, AusSpendentopf, Einnahme, Fehler, Kassenbuch, NachGewichten, NachSchluessel, Person,
    Spende, Storno, Teil, Umbuchung, Zahlung,
)
from wg_kasse.datenbank.basis import einstellung


def _kopie(buch: Kassenbuch) -> Kassenbuch:
    """Flache Kopie: neue Listen, dieselben Einträge (reicht zum Vergleichen der Kontostände)."""
    return Kassenbuch(list(buch.personen), list(buch.anteile), list(buch.ausgaben), list(buch.einnahmen),
                      list(buch.zahlungen), list(buch.spenden), list(buch.umbuchungen), buch.spendentopf_start,
                      list(buch.stornos))


def teile_zu_json(teile: list[Teil]) -> str:
    """Macht aus den Teil-Formularen einen lesbaren Text, z. B.
    [{"art": "spendentopf", "prozent": "25", "betrag": null}]"""
    liste = []
    for t in teile:
        v = t.verteilung
        if isinstance(v, NachSchluessel):
            eintrag = {"art": "schluessel", "kategorie": v.kategorie}
        elif isinstance(v, NachGewichten):
            eintrag = {"art": "gewichte", "werte": {k: str(Fraction(w)) for k, w in v.gewichte.items()}}
        elif isinstance(v, AusSpendentopf):
            eintrag = {"art": "spendentopf"}
        else:
            raise Fehler(f"Unbekannte Verteilungsart: {v!r}")
        eintrag["prozent"] = None if t.prozent is None else str(Fraction(t.prozent))
        eintrag["betrag"] = None if t.betrag is None else str(Fraction(t.betrag))
        liste.append(eintrag)
    return json.dumps(liste, ensure_ascii=False)


def teile_aus_json(text: str) -> list[Teil]:
    teile = []
    for e in json.loads(text):
        art = e["art"]
        if art == "schluessel":
            v = NachSchluessel(e["kategorie"])
        elif art == "gewichte":
            v = NachGewichten({k: Fraction(w) for k, w in e["werte"].items()})
        elif art == "spendentopf":
            v = AusSpendentopf()
        else:
            raise Fehler(f"Verteilungsart '{art}' in der Datenbank wird seit v1.1 nicht mehr unterstützt "
                         f"(von Hand aufteilen gibt es nicht mehr).")
        teile.append(Teil(v,
                          prozent=None if e["prozent"] is None else Fraction(e["prozent"]),
                          betrag=None if e["betrag"] is None else Fraction(e["betrag"])))
    return teile


def laden(db) -> Kassenbuch:
    buch = Kassenbuch(spendentopf_start=Fraction(einstellung(db, "spendentopf_start", "0")))
    nach_nummer = {"ausgaben": {}, "einnahmen": {}, "zahlungen": {}, "spenden": {}}   # für die Stornos
    for z in db.execute("SELECT * FROM personen ORDER BY rowid"):
        buch.personen.append(Person(z["name"], Fraction(z["startsaldo"]), z["eingezogen"], z["ausgezogen"],
                                    z["endabgerechnet"]))
    for z in db.execute("SELECT * FROM anteile"):
        buch.anteile.append(Anteil(z["person"], z["kategorie"], z["wert"], z["gueltig_ab"]))
    for z in db.execute("SELECT * FROM ausgaben ORDER BY id"):
        e = Ausgabe(z["monat"], Fraction(z["betrag"]), z["ausgelegt_von"], z["kategorie"],
                    teile_aus_json(z["teile"]), z["kommentar"],
                    date.fromisoformat(z["datum"]) if z["datum"] else None)
        buch.ausgaben.append(e)
        nach_nummer["ausgaben"][z["id"]] = e
    for z in db.execute("SELECT * FROM einnahmen ORDER BY id"):
        e = Einnahme(date.fromisoformat(z["datum"]), Fraction(z["betrag"]), z["kategorie"],
                     z["von"], kommentar=z["kommentar"])
        buch.einnahmen.append(e)
        nach_nummer["einnahmen"][z["id"]] = e
    for z in db.execute("SELECT * FROM zahlungen ORDER BY id"):
        e = Zahlung(z["person"], date.fromisoformat(z["datum"]), Fraction(z["betrag"]), z["notiz"])
        buch.zahlungen.append(e)
        nach_nummer["zahlungen"][z["id"]] = e
    for z in db.execute("SELECT * FROM spenden ORDER BY id"):
        e = Spende(date.fromisoformat(z["datum"]), Fraction(z["betrag"]), z["spender"], z["zweck"], z["kategorie"] or "")
        buch.spenden.append(e)
        nach_nummer["spenden"][z["id"]] = e
    for z in db.execute("SELECT * FROM umbuchungen ORDER BY id"):
        buch.umbuchungen.append(Umbuchung(z["monat"], z["von_konto"], z["an_konto"], Fraction(z["betrag"]), z["text"]))
    for z in db.execute("SELECT * FROM stornos ORDER BY id"):
        buch.stornos.append(Storno(z["monat"], nach_nummer[z["tabelle"]][z["eintrag"]], z["grund"]))
    return buch
