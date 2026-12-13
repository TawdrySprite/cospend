"""
status.py – Status (eingerichtet? offener Monat? …) und die Auswahllisten für die Oberfläche.
"""

from wg_kasse import datenbank as dbm
from wg_kasse.monate import monate_von_bis, naechster_monat
from wg_kasse.vertrag import AuswahlDTO, StatusDTO
from wg_kasse.dienste.hilfen import (
    alle_personen, eingerichtet, fahrzeug_namen, offene_personen, verteil_kategorien,
)


GEBER_VORSCHLAEGE = ["GmbH", "Verein"]                 # die häufigsten Geldgeber außer Personen


def status(db) -> StatusDTO:
    if not eingerichtet(db):
        return StatusDTO(eingerichtet=False)
    offen = dbm.offener_monat(db)
    return StatusDTO(eingerichtet=True, startmonat=dbm.startmonat(db), offener_monat=offen,
                     letzter_abschluss=dbm.letzter_abschluss(db), fahrzeuge=fahrzeug_namen(db),
                     monate=monate_von_bis(dbm.startmonat(db), offen), monate_mit_naechstem=monate_von_bis(dbm.startmonat(db), naechster_monat(offen)))


def geber_vorschlaege(db) -> list[str]:
    """Vorschläge für „Von wem“: Personen, GmbH, Verein und Namen, die schon einmal eingetragen wurden."""
    frueher = [z[0] for z in db.execute(
        "SELECT von FROM einnahmen UNION SELECT spender FROM spenden WHERE betrag NOT LIKE '-%'") if z[0]]
    liste = offene_personen(db) + GEBER_VORSCHLAEGE + sorted(frueher, key=str.casefold)
    return list(dict.fromkeys(liste))                     # doppelte weg, Reihenfolge bleibt


def auswahl(db) -> AuswahlDTO:
    if not eingerichtet(db):
        return AuswahlDTO([], [], [], [], [])
    return AuswahlDTO(offene_personen=offene_personen(db), alle_personen=alle_personen(db),
                      verteil_kategorien=verteil_kategorien(db),
                      fahrtenbuch_kategorien=dbm.fahrtenbuch_kategorien(db),
                      geber_vorschlaege=geber_vorschlaege(db),
                      fahrzeug_kategorien=[k for k in dbm.aktive_kategorien(db)
                                           if k in dbm.fahrzeug_kategorien_liste(db)])
