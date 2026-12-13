"""
uebersicht.py – Die Startseite (Kontostände, Checkliste), Monatsabschluss und Datensicherung.
"""

from pathlib import Path

from wg_kasse import datenbank as dbm
from wg_kasse.logik import erwarteter_revolut_stand, Fehler, kontostaende, kontrolle, SPENDENTOPF
from wg_kasse.vertrag import ErledigtDTO, KontoZeileDTO, UebersichtDTO
from wg_kasse.dienste.eingaben import MASKEN
from wg_kasse.dienste.hilfen import _eingerichtet_pruefen, fahrzeug_namen, sicherungsordner
from wg_kasse.dienste.eintraege import _gespeicherte


def uebersicht(db) -> UebersichtDTO:
    _eingerichtet_pruefen(db)
    buch = dbm.laden(db)
    letzter = dbm.letzter_abschluss(db)
    vorher = kontostaende(buch, letzter or "0000-00")
    jetzt = kontostaende(buch)
    personen = [KontoZeileDTO(p.name, vorher[p.name], jetzt[p.name],
                              "endabgerechnet" if p.endabgerechnet else
                              f"ausgezogen ({p.ausgezogen})" if p.ausgezogen else "")
                for p in buch.personen if p.endabgerechnet is None or vorher[p.name] != 0]
    try:
        revolut, kontrollfehler = kontrolle(buch), None
    except Fehler as f:
        revolut, kontrollfehler = erwarteter_revolut_stand(buch), str(f)
    # Checkliste vor dem Abschluss: was ist im offenen Monat eingetragen, was ist fällig?
    offen = dbm.offener_monat(db)
    quartalsende = offen[5:] in ("03", "06", "09", "12")
    auto_faellig = []
    for name in fahrzeug_namen(db):
        letzte_abr = dbm.letzte_autoabrechnung(db, name)
        if quartalsende and (letzte_abr is None or letzte_abr["bis"] < offen):
            auto_faellig.append(name)
    return UebersichtDTO(
        personen=personen, letzter=letzter, topf_vorher=vorher[SPENDENTOPF], topf_jetzt=jetzt[SPENDENTOPF],
        revolut=revolut, kontrollfehler=kontrollfehler,
        anzahl={m: len(_gespeicherte(db, m, offen)) for m in MASKEN}, auto_faellig=auto_faellig,
        endabrechnung_moeglich=[p.name for p in buch.personen
                                if p.ausgezogen and not p.endabgerechnet and p.ausgezogen < offen],
        offene_haken=dbm.offene_haken(db, offen))


def sicherung_erstellen(db, db_pfad: str, anlass: str = "") -> ErledigtDTO:
    pfad = dbm.sicherung_erstellen(db, sicherungsordner(db_pfad), anlass)
    return ErledigtDTO(text=f"Sicherung erstellt: {pfad}", datei=Path(pfad).name)


def monat_abschliessen(db, db_pfad: str, monat: str) -> ErledigtDTO:
    """Monat abschließen (mit allen Prüfungen in datenbank/) und danach automatisch sichern."""
    dbm.monat_abschliessen(db, monat)
    pfad = dbm.sicherung_erstellen(db, sicherungsordner(db_pfad), f"nach-abschluss-{monat}")
    return ErledigtDTO(text=f"Monat {monat} ist abgeschlossen. Sicherung erstellt: {Path(pfad).name}",
                       datei=Path(pfad).name)


def monat_wieder_oeffnen(db, monat: str, grund: str) -> ErledigtDTO:
    dbm.monat_wieder_oeffnen(db, monat, grund)
    return ErledigtDTO(text=f"Monat {monat} ist wieder offen. Nach der Korrektur bitte erneut abschließen.")
