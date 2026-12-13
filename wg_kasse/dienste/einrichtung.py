"""
einrichtung.py – Startwerte und Stammdaten: Personen, Kategorien und Fahrzeuge anlegen und ändern.
"""

from fractions import Fraction
from pathlib import Path

from wg_kasse import datenbank as dbm
from wg_kasse.auto import Fahrzeug
from wg_kasse.logik import euro, Fehler, OHNE_KATEGORIE
from wg_kasse.vertrag import EinrichtungDTO, ErledigtDTO, KategorieDTO, PersonDTO, SicherungDTO
from wg_kasse.dienste.eingaben import monat_pruefen, name_pruefen, pflicht
from wg_kasse.dienste.hilfen import _fahrzeug_dto, sicherungsordner


def einrichtung(db, db_pfad: str) -> EinrichtungDTO:
    personen = [PersonDTO(z["name"], Fraction(z["startsaldo"]), z["eingezogen"], z["ausgezogen"], z["endabgerechnet"])
                for z in db.execute("SELECT * FROM personen ORDER BY rowid")]
    fahrzeug_kat = dbm.fahrzeug_kategorien_liste(db)
    kategorien = [KategorieDTO(z["name"], bool(z["aktiv"]), bool(z["fahrtenbuch"]), z["name"] in fahrzeug_kat)
                  for z in db.execute("SELECT * FROM kategorien WHERE name != ? ORDER BY rowid", (OHNE_KATEGORIE,))]
    spendentopf = Fraction(dbm.einstellung(db, "spendentopf_start", "0"))
    ordner = Path(sicherungsordner(db_pfad))
    sicherungen = sorted(ordner.glob("*.db"), reverse=True)[:10] if ordner.exists() else []
    return EinrichtungDTO(
        startmonat=dbm.einstellung(db, "startmonat"), spendentopf=spendentopf,
        abgeschlossen=dbm.letzter_abschluss(db) is not None, personen=personen, kategorien=kategorien,
        fahrzeuge=[_fahrzeug_dto(z, loeschbar=dbm.fahrzeug_loeschbar(db, z["name"]))
                   for z in db.execute("SELECT * FROM fahrzeuge ORDER BY rowid").fetchall()],
        start_summe=sum((p.startsaldo for p in personen), Fraction(0)) + spendentopf,
        db_pfad=db_pfad, sicherungsordner=str(ordner),
        sicherungen=[SicherungDTO(s.name, round(s.stat().st_size / 1024)) for s in sicherungen])


def einrichten(db, startmonat: str, spendentopf: str) -> ErledigtDTO:
    dbm.einrichten(db, monat_pruefen(startmonat), euro(spendentopf or "0"))
    return ErledigtDTO(text="Startwerte gespeichert.")


def personen_anlegen(db, neu: list[tuple[str, str]]) -> ErledigtDTO:
    """neu: [(Name, Startsaldo als Text)]; Zeilen ohne Namen werden übersprungen."""
    liste = [(n.strip(), (s or "").strip()) for n, s in neu if n and n.strip()]
    if not liste:
        raise Fehler("Keine Namen eingetragen.")
    for n, _ in liste:
        name_pruefen(n)
    dbm.personen_anlegen(db, [(name, euro(saldo or "0")) for name, saldo in liste])
    return ErledigtDTO(text=f"{len(liste)} Person(en) angelegt, eingezogen ab {dbm.offener_monat(db)}. "
                            f"Bitte jetzt unter „Anteile“ ihre Anteile eintragen – ohne Anteile zahlen sie nichts.",
                       anzahl=len(liste))


def kategorien_anlegen(db, namen: list[str]) -> ErledigtDTO:
    neu = [k.strip() for k in namen if k.strip()]
    dbm.kategorien_anlegen(db, neu)
    return ErledigtDTO(text=f"{len(neu)} Kategorie(n) angelegt.", anzahl=len(neu))


def kategorie_aendern(db, name: str, aktiv: bool | None = None, fahrtenbuch: bool | None = None,
                      neuer_name: str | None = None) -> ErledigtDTO:
    if aktiv is not None:
        dbm.kategorie_aktiv_setzen(db, name, aktiv)
    if fahrtenbuch is not None:
        dbm.kategorie_fahrtenbuch_setzen(db, name, fahrtenbuch)
    if neuer_name is not None:
        neu = neuer_name.strip()
        dbm.kategorie_umbenennen(db, name, neu)
        return ErledigtDTO(text=f"Kategorie „{name}“ heißt jetzt „{neu}“ – überall, auch in früheren Monaten. "
                                f"Kontostände unverändert.")
    return ErledigtDTO()


def fahrzeug_anlegen(db, name: str, km_start: str, kategorie: str = "", halter: str = "",
                     verschleiss: str = "") -> ErledigtDTO:
    """Neues Fahrzeug. Ohne Kategorie: automatisch „Auto (Name)“."""
    name = name_pruefen(pflicht({"name": name}, "name", "Name"), "Fahrzeug")
    km = (km_start or "").strip()
    if not km.isdigit():
        raise Fehler("Bitte den km-Stand vor der ersten Fahrt als Zahl eintragen.")
    verschleiss = (verschleiss or "").strip()
    fz = Fahrzeug(name, (kategorie or "").strip() or f"Auto ({name})", int(km), halter or None,
                  euro(verschleiss, nur_cent=False) if verschleiss else None)
    dbm.fahrzeug_anlegen(db, fz)
    return ErledigtDTO(text=f"Fahrzeug {fz.name} angelegt (Kategorie „{fz.kategorie}“). "
                            f"Es steht jetzt oben unter „Auto“.")


def fahrzeug_aendern(db, name: str, neuer_name: str, km_start: str, halter: str = "",
                     verschleiss: str = "") -> ErledigtDTO:
    """Fahrzeug bearbeiten: Name, km-Stand zu Beginn, Halter, Verschleiß (Regeln in datenbank.fahrzeug_aendern)."""
    neuer_name = name_pruefen(pflicht({"name": neuer_name}, "name", "Name"), "Fahrzeug")
    km = (km_start or "").strip()
    if not km.isdigit():
        raise Fehler("Bitte den km-Stand zu Beginn als Zahl eintragen.")
    verschleiss = (verschleiss or "").strip()
    neu = Fahrzeug(neuer_name, "", int(km), (halter or "").strip() or None,
                   euro(verschleiss, nur_cent=False) if verschleiss else None)
    aenderungen = dbm.fahrzeug_aendern(db, name, neu)
    return ErledigtDTO(text=f"Fahrzeug {neuer_name} geändert: " + " · ".join(aenderungen) + ". "
                            f"Gilt ab der nächsten Abrechnung; gebuchte Abrechnungen bleiben unverändert.")


def fahrzeug_loeschen(db, name: str) -> ErledigtDTO:
    dbm.fahrzeug_entfernen(db, name)
    return ErledigtDTO(text=f"Fahrzeug {name} gelöscht.")
