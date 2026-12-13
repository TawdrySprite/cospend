"""
personen.py – Personen: anlegen, Einzug und Auszug, Endabrechnung, Startsaldo, umbenennen, löschen.
"""

import json
from fractions import Fraction

from wg_kasse import auto
from wg_kasse.logik import alle_posten, DIREKT_VOM_KONTO, Fehler, kontostaende, SPENDENTOPF, Umbuchung
from wg_kasse.anzeige import anzeigen
from wg_kasse.monate import naechster_monat
from wg_kasse.datenbank.basis import (
    letzter_abschluss, offener_monat, _protokoll, pruefe_offen, schreiben, startmonat,
)
from wg_kasse.datenbank.laden import laden
from wg_kasse.datenbank.pruefen import _person, _probe_verteilung
from wg_kasse.datenbank.eintraege import _umbuchung_speichern
from wg_kasse.datenbank.fahrzeuge import auto_daten, letzte_autoabrechnung


def person_anlegen(db, name: str, startsaldo: Fraction = Fraction(0), eingezogen: str | None = None):
    """Kurzform für eine Person (für Tests und Skripte; die Oberfläche nimmt personen_anlegen)."""
    personen_anlegen(db, [(name, startsaldo)], eingezogen)


def personen_anlegen(db, liste: list[tuple[str, Fraction]], eingezogen: str | None = None):
    """Legt mehrere Personen an – GANZ ODER GAR NICHT. liste: [(Name, Startsaldo), …].
    Alle werden zuerst geprüft (erlaubter Name, nicht doppelt); bei einem Fehler wird niemand angelegt."""
    eingezogen = eingezogen or offener_monat(db)
    pruefe_offen(db, eingezogen)
    vorhanden = {z["name"] for z in db.execute("SELECT name FROM personen")}
    neu = []
    for name, startsaldo in liste:
        name = name.strip()
        if not name or name in (SPENDENTOPF, DIREKT_VOM_KONTO):
            raise Fehler(f"'{name}' ist als Name nicht erlaubt.")
        if name in vorhanden or name in [n for n, _ in neu]:
            raise Fehler(f"Die Person '{name}' gibt es schon – es wurde niemand angelegt.")
        if startsaldo != 0 and letzter_abschluss(db) is not None:
            raise Fehler("Einen Startsaldo gibt es nur vor dem ersten Monatsabschluss. Spätere Beträge bitte als Zahlung eintragen.")
        neu.append((name, startsaldo))
    with schreiben(db):
        for name, startsaldo in neu:
            db.execute("INSERT INTO personen (name, startsaldo, eingezogen, ausgezogen, endabgerechnet) VALUES (?, ?, ?, NULL, NULL)",
                       (name, str(Fraction(startsaldo)), eingezogen))
            _protokoll(db, "Person angelegt", name, neu={"startsaldo": str(startsaldo), "eingezogen": eingezogen})


def nicht_abgerechnete_km(db, name: str) -> dict[str, Fraction]:
    """km dieser Person je Fahrzeug, die noch in keiner Autoabrechnung stecken."""
    ergebnis = {}
    for z in db.execute("SELECT name FROM fahrzeuge"):
        fz, fahrten, *_ = auto_daten(db, z["name"])
        letzte = letzte_autoabrechnung(db, fz.name)
        km = auto.km_pro_nutzer(fz, fahrten, naechster_monat(letzte["bis"]) if letzte else None, None)
        if km.get(name):
            ergebnis[fz.name] = km[name]
    return ergebnis


def person_auszug(db, name: str, letzter_monat: str):
    """SCHRITT 1: Person zieht aus. 'letzter_monat' ist der letzte Monat, in dem sie bei
    Schlüsseln mitzählt. Ihr Konto bleibt offen – z. B. für die Autoabrechnung am Quartalsende."""
    pruefe_offen(db, letzter_monat)
    if _person(db, name)["ausgezogen"] is not None:
        raise Fehler(f"{name} ist bereits ausgezogen.")
    vorher, nachher = laden(db), laden(db)
    next(p for p in nachher.personen if p.name == name).ausgezogen = letzter_monat
    _probe_verteilung(vorher, nachher, f"Der Auszug von {name}")
    with schreiben(db):
        db.execute("UPDATE personen SET ausgezogen = ? WHERE name = ?", (letzter_monat, name))
        _protokoll(db, "Auszug", name, neu={"ausgezogen": letzter_monat})


def person_endabrechnung(db, name: str, monat: str | None = None, auto_trotzdem: bool = False):
    """SCHRITT 2: Das Konto wird geschlossen.
    - Die Person muss ausgezogen sein.
    - Hat sie noch nicht abgerechnete Fahrten, kommt ein Hinweis: auf die Quartalsabrechnung
      warten oder eine Zwischenabrechnung machen. Mit auto_trotzdem=True wird der Hinweis bewusst
      übergangen (ihre km tragen dann die anderen).
    - Ihr Saldo muss unter 1 Cent liegen. Der Rest geht per Umbuchung an den Spendentopf."""
    monat = monat or offener_monat(db)
    pruefe_offen(db, monat)
    person = _person(db, name)
    if person["ausgezogen"] is None:
        raise Fehler(f"{name} ist noch nicht ausgezogen.")
    if person["endabgerechnet"] is not None:
        raise Fehler(f"{name} ist bereits endabgerechnet.")
    if monat <= person["ausgezogen"]:
        raise Fehler(f"Die Endabrechnung von {name} geht erst, wenn der Auszugsmonat "
                     f"{person['ausgezogen']} abgeschlossen ist.")
    offen = nicht_abgerechnete_km(db, name)
    if offen and not auto_trotzdem:
        liste = ", ".join(f"{km} km mit {fz}" for fz, km in offen.items())
        raise Fehler(f"{name} hat noch nicht abgerechnete Fahrten ({liste}). Bitte die Autoabrechnung "
                     f"abwarten, eine Zwischenabrechnung machen – oder den Hinweis bewusst übergehen.")
    saldo = kontostaende(laden(db))[name]
    if abs(saldo) >= Fraction(1, 100):
        raise Fehler(f"{name} hat noch {anzeigen(saldo)} offen. Bitte erst ausgleichen (Zahlung eintragen).")
    with schreiben(db):
        if saldo != 0:
            _umbuchung_speichern(db, Umbuchung(monat, name, SPENDENTOPF, saldo, f"Rundungsausgleich {name}"))
        db.execute("UPDATE personen SET endabgerechnet = ? WHERE name = ?", (monat, name))
        _protokoll(db, "Endabrechnung", name, neu={"endabgerechnet": monat, "rest_an_spendentopf": str(saldo)})


def person_auszug_zuruecknehmen(db, name: str):
    """Ein versehentlicher Auszug kann zurückgenommen werden, solange danach kein Monat abgeschlossen ist."""
    person = _person(db, name)
    if person["ausgezogen"] is None:
        raise Fehler(f"{name} ist nicht ausgezogen.")
    if person["endabgerechnet"] is not None:
        raise Fehler(f"{name} ist bereits endabgerechnet.")
    letzter = letzter_abschluss(db)
    if letzter is not None and letzter > person["ausgezogen"]:
        raise Fehler(f"Nach dem Auszug ({person['ausgezogen']}) wurde schon ein Monat abgeschlossen.")
    with schreiben(db):
        db.execute("UPDATE personen SET ausgezogen = NULL WHERE name = ?", (name,))
        _protokoll(db, "Auszug zurückgenommen", name, alt={"ausgezogen": person["ausgezogen"]})


def person_startsaldo_aendern(db, name: str, startsaldo: Fraction):
    """Tippfehler beim Startsaldo korrigieren – nur vor dem ersten Monatsabschluss."""
    if letzter_abschluss(db) is not None:
        raise Fehler("Startsalden können nach dem ersten Monatsabschluss nicht mehr geändert werden.")
    alt = _person(db, name)["startsaldo"]
    with schreiben(db):
        db.execute("UPDATE personen SET startsaldo = ? WHERE name = ?", (str(Fraction(startsaldo)), name))
        _protokoll(db, "Startsaldo geändert", name, alt, str(Fraction(startsaldo)))


def person_einzug_aendern(db, name: str, monat: str):
    """Einzugsmonat korrigieren – nur solange alle betroffenen Monate offen sind,
    also weder der alte noch der neue Einzugsmonat abgeschlossen ist. Die Anteile, die beim Einzug
    galten, gelten danach ab dem neuen Einzugsmonat:
      - früher eingezogen: Anteile ab dem alten Einzugsmonat gelten schon ab dem neuen;
      - später eingezogen: je Kategorie gilt der zuletzt eingetragene Wert ab dem neuen Monat,
        ältere Werte davor fallen weg (da wohnte die Person ja noch nicht hier).
    Vor dem Speichern wird probeweise alles durchgerechnet (wie bei den Anteilen)."""
    person = _person(db, name)
    alt = person["eingezogen"]
    if monat == alt:
        raise Fehler(f"{name} ist schon ab {alt} eingezogen.")
    if monat < startmonat(db):
        raise Fehler(f"Der Einzugsmonat kann nicht vor dem Startmonat {startmonat(db)} liegen.")
    letzter = letzter_abschluss(db)
    if letzter is not None and min(alt, monat) <= letzter:
        raise Fehler(f"Der Einzugsmonat lässt sich nur ändern, solange die betroffenen Monate offen sind – "
                     f"{min(alt, monat)} ist schon abgeschlossen.")
    if person["ausgezogen"] is not None and monat > person["ausgezogen"]:
        raise Fehler(f"{name} ist mit {person['ausgezogen']} ausgezogen – der Einzug muss davor liegen.")
    vorher, nachher = laden(db), laden(db)
    next(p for p in nachher.personen if p.name == name).eingezogen = monat
    eigene = [a for a in nachher.anteile if a.person == name]
    andere = [a for a in nachher.anteile if a.person != name]
    neu_eigene = []
    for k in dict.fromkeys(a.kategorie for a in eigene):
        reihe = sorted((a for a in eigene if a.kategorie == k), key=lambda a: a.gueltig_ab)
        schon_da = any(a.gueltig_ab == monat for a in reihe)
        if monat < alt:
            for a in reihe:
                if a.gueltig_ab == alt and not schon_da:
                    a.gueltig_ab = monat
                neu_eigene.append(a)
        else:
            davor = [a for a in reihe if a.gueltig_ab < monat]
            if davor and not schon_da:
                davor[-1].gueltig_ab = monat                     # der zuletzt gültige Wert gilt ab dem Einzug
                neu_eigene.append(davor[-1])
            neu_eigene += [a for a in reihe if a.gueltig_ab >= monat and a is not (davor[-1] if davor else None)]
    nachher.anteile = andere + neu_eigene
    _probe_verteilung(vorher, nachher, f"Die Änderung des Einzugsmonats von {name}")
    with schreiben(db):
        db.execute("UPDATE personen SET eingezogen = ? WHERE name = ?", (monat, name))
        db.execute("DELETE FROM anteile WHERE person = ?", (name,))
        for a in neu_eigene:
            db.execute("INSERT INTO anteile (person, kategorie, wert, gueltig_ab) VALUES (?, ?, ?, ?)", (a.person, a.kategorie, a.wert, a.gueltig_ab))
        _protokoll(db, "Einzugsmonat geändert", name, alt={"eingezogen": alt}, neu={"eingezogen": monat})


def person_verwendet(db, name: str) -> list[str]:
    """Warum eine Person nicht gelöscht werden kann (leere Liste = Löschen erlaubt)."""
    gruende = []
    if any(p.konto == name for p in alle_posten(laden(db))):
        gruende.append("hat Buchungen")
    if letzter_abschluss(db) is not None and Fraction(_person(db, name)["startsaldo"]) != 0:
        gruende.append("hat einen Startsaldo")
    muster = json.dumps(name, ensure_ascii=False)            # so steht der Name in den JSON-Feldern
    for tabelle, spalte in (("ausgaben", "teile"), ("einnahmen", "teile"),
                            ("sonstige_fahrzeugkosten", "teile"), ("fahrten", "mitfahrer")):
        if db.execute(f"SELECT 1 FROM {tabelle} WHERE instr({spalte}, ?) > 0", (muster,)).fetchone():
            gruende.append(f"kommt in {tabelle} vor")
    for tabelle, spalte in (("tankungen", "bezahlt_von"), ("fixkosten", "bezahlt_von"),
                            ("sonstige_fahrzeugkosten", "bezahlt_von"), ("fahrzeuge", "halter")):
        if db.execute(f"SELECT 1 FROM {tabelle} WHERE {spalte} = ?", (name,)).fetchone():
            gruende.append(f"kommt in {tabelle} vor")
    return gruende


def person_loeschen(db, name: str):
    """Löscht eine versehentlich angelegte Person – nur, wenn sie noch nirgends vorkommt."""
    _person(db, name)
    gruende = person_verwendet(db, name)
    if gruende:
        raise Fehler(f"{name} kann nicht gelöscht werden ({', '.join(gruende)}).")
    with schreiben(db):
        db.execute("DELETE FROM anteile WHERE person = ?", (name,))
        db.execute("DELETE FROM personen WHERE name = ?", (name,))
        _protokoll(db, "Person gelöscht", name)


def _teile_umbenennen(text: str, alt: str, neu: str) -> str:
    """Ersetzt einen Personennamen in gespeicherten Teilen (JSON): in den km-Gewichten der
    Autoabrechnung stehen die Namen als Schlüssel."""
    teile = json.loads(text)
    for t in teile:
        if "werte" in t:
            t["werte"] = {(neu if k == alt else k): w for k, w in t["werte"].items()}
    return json.dumps(teile, ensure_ascii=False)


def person_umbenennen(db, alt: str, neu: str):
    """Gibt einer Person einen neuen Namen – überall: Buchungen, Anteile, Aufteilungen, Fahrten,
    Tanken, Fahrzeug-Halter. An keinem Betrag ändert sich etwas; das wird vor dem Speichern
    nachgerechnet (Probe): jeder Kontostand muss danach genau gleich sein, nur unter dem neuen Namen.
    Das Protokoll bleibt, wie es war (es dokumentiert, was damals passiert ist), und bekommt einen
    Eintrag „Person umbenannt“. Gilt auch für abgeschlossene Monate – dort ändert sich nur der Name."""
    neu = neu.strip()
    person = _person(db, alt)
    if neu == alt:
        raise Fehler("Der neue Name ist derselbe wie der alte.")
    if not neu or neu in (SPENDENTOPF, DIREKT_VOM_KONTO):
        raise Fehler(f"'{neu}' ist als Name nicht erlaubt.")
    if db.execute("SELECT 1 FROM personen WHERE name = ?", (neu,)).fetchone():
        raise Fehler(f"Die Person '{neu}' gibt es schon.")
    if db.execute("SELECT 1 FROM kategorien WHERE name = ?", (neu,)).fetchone():
        raise Fehler(f"'{neu}' ist schon der Name einer Kategorie – Personen und Kategorien brauchen "
                     f"verschiedene Namen (z. B. bei „Für wen“ im Fahrtenbuch).")
    vorher = kontostaende(laden(db))
    with schreiben(db):
        # neue Zeile anlegen, alle Verweise umhängen, alte Zeile löschen (so bleiben die REFERENCES-Regeln erfüllt)
        db.execute("INSERT INTO personen (name, startsaldo, eingezogen, ausgezogen, endabgerechnet) VALUES (?, ?, ?, ?, ?)", (neu, person["startsaldo"], person["eingezogen"],
                                                                    person["ausgezogen"], person["endabgerechnet"]))
        for tabelle, spalte in (("anteile", "person"), ("ausgaben", "ausgelegt_von"), ("zahlungen", "person"),
                                ("umbuchungen", "von_konto"), ("umbuchungen", "an_konto"), ("fahrzeuge", "halter"),
                                ("tankungen", "bezahlt_von"), ("fixkosten", "bezahlt_von"),
                                ("sonstige_fahrzeugkosten", "bezahlt_von")):
            db.execute(f"UPDATE {tabelle} SET {spalte} = ? WHERE {spalte} = ?", (neu, alt))
        for tabelle in ("ausgaben", "einnahmen", "sonstige_fahrzeugkosten"):
            for z in db.execute(f"SELECT id, teile FROM {tabelle}").fetchall():
                neu_text = _teile_umbenennen(z["teile"], alt, neu)
                if neu_text != z["teile"]:
                    db.execute(f"UPDATE {tabelle} SET teile = ? WHERE id = ?", (neu_text, z["id"]))
        for z in db.execute("SELECT id, mitfahrer FROM fahrten").fetchall():
            liste = json.loads(z["mitfahrer"])
            if alt in liste:
                db.execute("UPDATE fahrten SET mitfahrer = ? WHERE id = ?",
                           (json.dumps([neu if m == alt else m for m in liste], ensure_ascii=False), z["id"]))
        db.execute("DELETE FROM personen WHERE name = ?", (alt,))
        # Probe: alle Kontostände genau wie vorher – nur der Name ist neu
        nachher = kontostaende(laden(db))
        erwartet = {(neu if k == alt else k): v for k, v in vorher.items()}
        if nachher != erwartet:
            raise Fehler("Beim Umbenennen würden sich Kontostände ändern – es wurde nichts geändert.")
        _protokoll(db, "Person umbenannt", neu, alt={"name": alt}, neu={"name": neu})
