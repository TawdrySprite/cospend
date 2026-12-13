"""
personen.py – Personen: Liste mit Kontoständen, Auszug, Endabrechnung, Korrekturen, Löschen.
"""

from wg_kasse import datenbank as dbm
from wg_kasse.logik import euro, Fehler, kontostaende
from wg_kasse.monate import monate_von_bis, naechster_monat
from wg_kasse.vertrag import ErledigtDTO, PersonenDTO, PersonZeileDTO
from wg_kasse.dienste.eingaben import monat_pruefen, name_pruefen
from wg_kasse.dienste.hilfen import _eingerichtet_pruefen


def personen(db) -> PersonenDTO:
    _eingerichtet_pruefen(db)
    buch = dbm.laden(db)
    stand = kontostaende(buch)
    offen_ab = dbm.offener_monat(db)
    zeilen = [PersonZeileDTO(
        name=p.name, startsaldo=p.startsaldo, eingezogen=p.eingezogen, ausgezogen=p.ausgezogen,
        endabgerechnet=p.endabgerechnet, stand=stand[p.name], km=dbm.nicht_abgerechnete_km(db, p.name),
        loeschbar=not dbm.person_verwendet(db, p.name),
        endabrechnung_moeglich=p.ausgezogen is not None and p.endabgerechnet is None and p.ausgezogen < offen_ab)
        for p in buch.personen]
    plus2 = naechster_monat(naechster_monat(offen_ab))
    return PersonenDTO(personen=zeilen, offen_ab=offen_ab, auszugsmonate=monate_von_bis(offen_ab, plus2),
                       einzugsmonate=monate_von_bis(offen_ab, naechster_monat(plus2)),
                       vor_erstem_abschluss=dbm.letzter_abschluss(db) is None)


def person_auszug(db, name: str, monat: str) -> ErledigtDTO:
    dbm.person_auszug(db, name, monat_pruefen(monat))
    return ErledigtDTO(text=f"{name}: Auszug eingetragen. Ab {naechster_monat(monat)} zählt {name} bei keinem "
                            f"Schlüssel mehr mit. Das Konto bleibt offen bis zur Endabrechnung.")


def person_auszug_zuruecknehmen(db, name: str) -> ErledigtDTO:
    dbm.person_auszug_zuruecknehmen(db, name)
    return ErledigtDTO(text=f"{name}: Auszug zurückgenommen.")


def person_endabrechnung(db, name: str, auto_trotzdem: bool = False) -> ErledigtDTO:
    dbm.person_endabrechnung(db, name, auto_trotzdem=auto_trotzdem)
    return ErledigtDTO(text=f"{name} ist endabgerechnet, das Konto ist geschlossen.")


def person_aendern(db, name: str, neuer_name: str | None = None, startsaldo: str | None = None,
                   eingezogen: str | None = None) -> ErledigtDTO:
    if eingezogen is not None:
        dbm.person_einzug_aendern(db, name, monat_pruefen(eingezogen))
        return ErledigtDTO(text=f"{name}: eingezogen jetzt ab {eingezogen}.")
    if startsaldo is not None:
        dbm.person_startsaldo_aendern(db, name, euro(startsaldo or "0"))
        return ErledigtDTO(text=f"{name}: Startsaldo geändert.")
    if neuer_name is not None:
        neu = name_pruefen(neuer_name.strip())
        dbm.person_umbenennen(db, name, neu)
        return ErledigtDTO(text=f"{name} heißt jetzt {neu} – überall, auch in früheren Monaten. "
                                f"Kontostände unverändert.")
    raise Fehler("Nichts zu ändern angegeben.")


def person_loeschen(db, name: str) -> ErledigtDTO:
    dbm.person_loeschen(db, name)
    return ErledigtDTO(text=f"{name} gelöscht.")
