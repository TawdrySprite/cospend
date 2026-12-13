"""Hilfsfunktionen für die Browser-Tests: Testdaten anlegen und Werte aus der Datenbank lesen."""

from wg_kasse import datenbank as dbm
from wg_kasse.logik import euro, kontostaende

PERSONEN = ["Anna", "Ben", "Carla"]
KATEGORIEN = ["Einkauf", "Hausprojekt", "Auto (Micra)"]


def grunddaten(db_pfad, startmonat="2027-01"):
    """Start 2027-01, Spendentopf 100 €, Anna/Ben/Carla mit Startsaldo 50 / 0 / −20,50,
    Kategorien Einkauf, Hausprojekt, Auto (Micra); alle haben überall Anteil 100."""
    db = dbm.oeffnen(db_pfad)
    dbm.einrichten(db, startmonat, euro("100"))
    for name, saldo in zip(PERSONEN, ["50", "0", "-20,50"]):
        dbm.person_anlegen(db, name, euro(saldo))
    for k in KATEGORIEN:
        dbm.kategorie_anlegen(db, k)
    for p in PERSONEN:
        for k in KATEGORIEN[:2]:
            dbm.anteil_setzen(db, p, k, 100, startmonat)
    db.close()


def micra(db_pfad):
    """Fahrzeug Micra (kein Halter), km-Stand 1000."""
    from wg_kasse.auto import Fahrzeug
    db = dbm.oeffnen(db_pfad)
    dbm.fahrzeug_anlegen(db, Fahrzeug("Micra", "Auto (Micra)", 1000))
    db.close()


def buch(db_pfad):
    db = dbm.oeffnen(db_pfad)
    try:
        return dbm.laden(db)
    finally:
        db.close()


def staende(db_pfad):
    return kontostaende(buch(db_pfad))


def abfrage(db_pfad, sql, *werte):
    db = dbm.oeffnen(db_pfad)
    try:
        return [dict(z) for z in db.execute(sql, werte)]
    finally:
        db.close()
