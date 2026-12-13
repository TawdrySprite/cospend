"""
anteile.py – Anteile je Person und Kategorie lesen, setzen und zurücknehmen.
"""

from wg_kasse import datenbank as dbm
from wg_kasse.logik import gueltige_anteile
from wg_kasse.monate import monate_von_bis, naechster_monat
from wg_kasse.vertrag import AnteilAenderungDTO, AnteileDTO, ErledigtDTO
from wg_kasse.dienste.eingaben import FehlerMitFeldern, monat_pruefen
from wg_kasse.dienste.hilfen import _eingerichtet_pruefen, verteil_kategorien


def _anteile_personen(buch, monat):
    return [p.name for p in buch.personen if p.wohnt_im(monat) and p.endabgerechnet is None]


def anteile(db, monat: str | None) -> AnteileDTO:
    _eingerichtet_pruefen(db)
    offen = dbm.offener_monat(db)
    monat = monat_pruefen(monat or offen)
    buch = dbm.laden(db)
    kategorien = verteil_kategorien(db)
    return AnteileDTO(
        monat=monat, monate=[m for m in monate_von_bis(dbm.startmonat(db), naechster_monat(offen)) if m >= offen],
        personen=_anteile_personen(buch, monat), kategorien=kategorien,
        aktuell={k: {p: int(w) for p, w in gueltige_anteile(buch, k, monat).items()} for k in kategorien},
        offene_aenderungen=[AnteilAenderungDTO(a["person"], a["kategorie"], a["gueltig_ab"], a["wert"], a["davor"])
                            for a in dbm.anteile_in_offenen_monaten(db)])


def anteile_setzen(db, monat: str, werte: dict[str, str]) -> ErledigtDTO:
    """werte: {"Person|Kategorie": Text}. Fehlt ein Feld, zählt 0. Gespeichert werden nur Änderungen,
    alle zusammen – ganz oder gar nicht."""
    _eingerichtet_pruefen(db)
    monat_pruefen(monat)
    buch = dbm.laden(db)
    kategorien = verteil_kategorien(db)
    aenderungen, meldungen, felder = [], [], []
    for p in _anteile_personen(buch, monat):
        for k in kategorien:
            aktuell = gueltige_anteile(buch, k, monat)
            text = str(werte.get(f"{p}|{k}") or "").strip() or "0"
            if not text.isdigit() or not 0 <= int(text) <= 100:
                meldungen.append(f"{p} / {k}: '{text}' ist keine Zahl von 0 bis 100.")
                felder.append(f"{p}|{k}")
            elif int(text) != aktuell.get(p, 0):
                aenderungen.append((p, k, int(text)))
    if meldungen:
        raise FehlerMitFeldern(meldungen, felder)
    dbm.anteile_setzen(db, aenderungen, monat)
    return ErledigtDTO(text=f"{len(aenderungen)} Anteil(e) ab {monat} geändert.", anzahl=len(aenderungen))


def anteil_zuruecknehmen(db, person: str, kategorie: str, gueltig_ab: str) -> ErledigtDTO:
    dbm.anteil_loeschen(db, person, kategorie, gueltig_ab)
    return ErledigtDTO(text=f"Anteil {person} / {kategorie} ab {gueltig_ab} zurückgenommen – es gilt wieder "
                            f"der Wert davor.")
