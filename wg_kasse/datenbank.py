"""
datenbank.py – Speichern und Laden von CoSpend.

Alle Daten liegen in EINER Datei (SQLite-Datenbank, z. B. 'wg_kasse.db').
Diese Datei kann man kopieren, sichern und weitergeben.

Hier wird NICHTS berechnet. Diese Datei speichert die Formulare aus logik.py
und lädt sie wieder. Zusätzlich schützt sie drei Regeln:
  1. Abgeschlossene Monate können nicht mehr verändert werden.
  2. Jede Änderung wird im Protokoll festgehalten (wann, was, alt, neu, Grund).
  3. Namen und Kategorien müssen existieren – Tippfehler werden abgelehnt.

Kleines SQL-Wörterbuch (SQL ist die Sprache, mit der man Datenbanken anspricht):
  CREATE TABLE  = Tabelle anlegen       INSERT INTO = Zeile hinzufügen
  SELECT        = Zeilen lesen          UPDATE      = Zeile ändern
  DELETE        = Zeile löschen         WHERE       = "nur die Zeilen, bei denen …"
  Ein '?' im SQL ist ein Platzhalter. Der Wert wird sicher von Python eingesetzt.
"""

import json
import sqlite3
from contextlib import contextmanager
from datetime import date, datetime
from fractions import Fraction

from wg_kasse import auto, migrationen
from wg_kasse.auto import Fahrt, Fahrzeug, Fixkosten, SonstigeKosten, Tankung
from wg_kasse.logik import (
    DIREKT_VOM_KONTO, OHNE_KATEGORIE, SPENDENTOPF, Anteil, AusSpendentopf, Ausgabe, Einnahme, Fehler,
    Kassenbuch, NachGewichten, NachSchluessel, Person, Spende, Storno, Teil,
    Umbuchung, Zahlung, alle_posten, anzeigen, kontostaende, kontrolle, monat_von, naechster_monat,
    teilbetraege,
)

# Beträge werden als exakter Bruch-Text gespeichert, z. B. '100/3' oder '1234/100'.
# Datum als 'JJJJ-MM-TT', Monat als 'JJJJ-MM'.
# Das Schema (welche Tabellen und Spalten es gibt) steht seit v2.0 in migrationen.py:
# jede Änderung ist dort eine nummerierte Migration. Beschreibung aller Tabellen: docs/DATENBANK.md

EINTRAGS_TABELLEN = ("ausgaben", "einnahmen", "zahlungen", "spenden", "umbuchungen", "stornos")


# =============================================================================
# 1. Öffnen, Schreiben, Protokoll
# =============================================================================

def oeffnen(pfad: str) -> sqlite3.Connection:
    """Öffnet die Datenbank-Datei (legt sie an, falls es sie noch nicht gibt) und bringt das Schema
    auf den Stand dieses Programms (migrationen.py – vorher automatisch eine Sicherung)."""
    db = sqlite3.connect(pfad)
    db.row_factory = sqlite3.Row            # Zeilen lassen sich dann per Spaltenname lesen
    db.execute("PRAGMA foreign_keys = ON")  # REFERENCES-Regeln wirklich durchsetzen
    try:
        migrationen.aktualisieren(db, pfad)
    except Exception:
        db.close()
        raise
    return db


@contextmanager
def schreiben(db: sqlite3.Connection):
    """Alles in einem 'with schreiben(db):'-Block wird ganz oder gar nicht gespeichert.
    Geht mittendrin etwas schief, bleibt die Datenbank wie vorher."""
    try:
        with db:                            # speichert am Ende, oder macht bei Fehler alles rückgängig
            yield
    except sqlite3.IntegrityError as fehler:
        raise Fehler(f"Ungültige Eingabe (unbekannter Name/Kategorie oder doppelter Eintrag): {fehler}") from None


def _protokoll(db, aktion: str, was: str, alt=None, neu=None, grund: str = ""):
    db.execute("INSERT INTO protokoll (zeitpunkt, aktion, was, alt, neu, grund) VALUES (?, ?, ?, ?, ?, ?)",
               (datetime.now().isoformat(timespec="seconds"), aktion, was,
                json.dumps(alt, ensure_ascii=False) if alt is not None else None,
                json.dumps(neu, ensure_ascii=False) if neu is not None else None,
                grund))


def protokoll(db) -> list[dict]:
    return [dict(z) for z in db.execute("SELECT * FROM protokoll ORDER BY id")]


# =============================================================================
# 2. Einstellungen und Monatsabschlüsse
# =============================================================================

def einstellung(db, schluessel: str, vorgabe=None):
    zeile = db.execute("SELECT wert FROM einstellungen WHERE schluessel = ?", (schluessel,)).fetchone()
    return zeile["wert"] if zeile else vorgabe


def einrichten(db, startmonat: str, spendentopf_start: Fraction = Fraction(0)):
    """Erster Schritt: ab welchem Monat die Kasse läuft und was im Spendentopf liegt."""
    if letzter_abschluss(db) is not None:
        raise Fehler("Die Startwerte können nach dem ersten Monatsabschluss nicht mehr geändert werden.")
    with schreiben(db):
        for schluessel, wert in (("startmonat", startmonat), ("spendentopf_start", str(Fraction(spendentopf_start)))):
            alt = einstellung(db, schluessel)
            db.execute("INSERT OR REPLACE INTO einstellungen (schluessel, wert) VALUES (?, ?)", (schluessel, wert))
            _protokoll(db, "Einrichtung", schluessel, alt, wert)


def startmonat(db) -> str:
    monat = einstellung(db, "startmonat")
    if monat is None:
        raise Fehler("Die Kasse ist noch nicht eingerichtet (Startmonat fehlt).")
    return monat


def letzter_abschluss(db) -> str | None:
    """Der neueste abgeschlossene Monat, oder None, wenn noch keiner abgeschlossen ist."""
    return db.execute("SELECT MAX(monat) AS m FROM monatsabschluesse").fetchone()["m"]


def offener_monat(db) -> str:
    """Der Monat, der gerade bearbeitet wird (der erste nicht abgeschlossene)."""
    letzter = letzter_abschluss(db)
    return startmonat(db) if letzter is None else naechster_monat(letzter)


def pruefe_offen(db, monat: str):
    """REGEL: In abgeschlossenen Monaten darf nichts mehr geändert werden."""
    if monat < startmonat(db):
        raise Fehler(f"{monat} liegt vor dem Startmonat {startmonat(db)}.")
    letzter = letzter_abschluss(db)
    if letzter is not None and monat <= letzter:
        raise Fehler(f"Der Monat {monat} ist bereits abgeschlossen.")


def monat_abschliessen(db, monat: str):
    """Schließt den offenen Monat ab – nur wenn die Kontrolle gegen Revolut aufgeht."""
    if monat != offener_monat(db):
        raise Fehler(f"Als Nächstes kann nur {offener_monat(db)} abgeschlossen werden.")
    revolut = kontrolle(laden(db), monat)   # meldet einen Fehler, falls die Rechnung nicht aufgeht
    with schreiben(db):
        db.execute("INSERT INTO monatsabschluesse (monat, abgeschlossen_am) VALUES (?, ?)",
                   (monat, datetime.now().isoformat(timespec="seconds")))
        _protokoll(db, "Monatsabschluss", monat, neu={"revolut_soll": anzeigen(revolut)})


def monat_wieder_oeffnen(db, monat: str, grund: str):
    """Ausnahme: den zuletzt abgeschlossenen Monat wieder öffnen. Ein Grund ist Pflicht."""
    if not grund.strip():
        raise Fehler("Zum Wiederöffnen bitte einen Grund angeben.")
    if monat != letzter_abschluss(db):
        raise Fehler(f"Nur der zuletzt abgeschlossene Monat ({letzter_abschluss(db)}) kann wieder geöffnet werden.")
    with schreiben(db):
        db.execute("DELETE FROM monatsabschluesse WHERE monat = ?", (monat,))
        _protokoll(db, "Monat wieder geöffnet", monat, grund=grund)


# =============================================================================
# 3. Einrichtung: Personen, Kategorien, Anteile
# =============================================================================

def person_anlegen(db, name: str, startsaldo: Fraction = Fraction(0), eingezogen: str | None = None):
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


def _person(db, name: str) -> sqlite3.Row:
    zeile = db.execute("SELECT * FROM personen WHERE name = ?", (name,)).fetchone()
    if zeile is None:
        raise Fehler(f"Unbekannte Person '{name}'.")
    return zeile


def _pruefe_konto_offen(db, *namen: str):
    """Auf ein geschlossenes (endabgerechnetes) Konto darf nichts mehr gebucht werden."""
    for name in namen:
        zeile = db.execute("SELECT endabgerechnet FROM personen WHERE name = ?", (name,)).fetchone()
        if zeile is not None and zeile["endabgerechnet"] is not None:
            raise Fehler(f"Das Konto von {name} ist seit {zeile['endabgerechnet']} geschlossen.")


def _probe_verteilung(vorher: Kassenbuch, nachher: Kassenbuch, was: str):
    """SICHERUNG: Rechnet nach einer Änderung an Anteilen oder Personen alles probeweise durch.
    Kann danach eine schon eingetragene Buchung nicht mehr verteilt werden (z. B. niemand trägt
    mehr eine Kategorie), wird die Änderung abgelehnt – sonst könnten Seiten nicht mehr rechnen."""
    try:
        alle_posten(nachher)
        _pruefe_geschlossene_konten(vorher, nachher)
    except Fehler as f:
        raise Fehler(f"{was} wurde nicht gespeichert, weil eine schon eingetragene Buchung dann nicht mehr "
                     f"verteilt werden könnte: {f} Bitte zuerst die Anteile anpassen oder die Buchung ändern.") from None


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
    """SCHRITT 2: Das Konto wird geschlossen (Plan 3.5).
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
    """Einzugsmonat korrigieren (Wunsch der WG, v1.1) – nur solange alle betroffenen Monate offen sind,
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


def kategorie_anlegen(db, name: str):
    kategorien_anlegen(db, [name])


def kategorien_anlegen(db, namen: list[str]):
    """Legt mehrere Kategorien an – GANZ ODER GAR NICHT (doppelte Namen werden vorher erkannt)."""
    vorhanden = {z["name"] for z in db.execute("SELECT name FROM kategorien")}
    neu = []
    for name in namen:
        name = name.strip()
        if not name:
            raise Fehler("Die Kategorie braucht einen Namen.")
        if name in vorhanden or name in neu:
            raise Fehler(f"Die Kategorie '{name}' gibt es schon – es wurde keine angelegt.")
        neu.append(name)
    with schreiben(db):
        for name in neu:
            db.execute("INSERT INTO kategorien (name, aktiv) VALUES (?, 1)", (name,))
            _protokoll(db, "Kategorie angelegt", name)


def kategorie_aktiv_setzen(db, name: str, aktiv: bool):
    with schreiben(db):
        if db.execute("UPDATE kategorien SET aktiv = ? WHERE name = ?", (int(aktiv), name)).rowcount == 0:
            raise Fehler(f"Unbekannte Kategorie '{name}'.")
        _protokoll(db, "Kategorie aktiv" if aktiv else "Kategorie inaktiv", name)


def kategorie_fahrtenbuch_setzen(db, name: str, auswaehlbar: bool):
    """Haken „im Fahrtenbuch auswählbar“: gilt für alle Fahrzeuge. Schon eingetragene Fahrten bleiben."""
    with schreiben(db):
        if db.execute("UPDATE kategorien SET fahrtenbuch = ? WHERE name = ?", (int(auswaehlbar), name)).rowcount == 0:
            raise Fehler(f"Unbekannte Kategorie '{name}'.")
        _protokoll(db, "Kategorie im Fahrtenbuch" if auswaehlbar else "Kategorie nicht im Fahrtenbuch", name)


def fahrtenbuch_kategorien(db) -> list[str]:
    """Kategorien für „Für wen“ im Fahrtenbuch: aktiv, angehakt und keine Fahrzeug-Kategorie."""
    fahrzeug = fahrzeug_kategorien_liste(db)
    return [z["name"] for z in db.execute("SELECT name FROM kategorien WHERE aktiv = 1 AND fahrtenbuch = 1 "
                                          "AND name != ? ORDER BY rowid", (OHNE_KATEGORIE,)) if z["name"] not in fahrzeug]


def kategorie_umbenennen(db, alt: str, neu: str):
    """Gibt einer Kategorie einen neuen Namen – überall: Anteile, Buchungen, Spenden, Fahrzeuge,
    gespeicherte Teile der Autoabrechnung, Fahrten („Für wen“). Wie beim Umbenennen von Personen:
    Beträge ändern sich nicht (Probe: alle Kontostände genau gleich), das Protokoll bleibt, wie es war."""
    neu = neu.strip()
    if alt == OHNE_KATEGORIE or db.execute("SELECT 1 FROM kategorien WHERE name = ?", (alt,)).fetchone() is None:
        raise Fehler(f"Unbekannte Kategorie '{alt}'.")
    if neu == alt:
        raise Fehler("Der neue Name ist derselbe wie der alte.")
    _kategorie_name_frei_pruefen(db, neu)
    vorher = kontostaende(laden(db))
    with schreiben(db):
        _kategorie_namen_ersetzen(db, alt, neu)
        if kontostaende(laden(db)) != vorher:                    # Probe
            raise Fehler("Beim Umbenennen würden sich Kontostände ändern – es wurde nichts geändert.")
        _protokoll(db, "Kategorie umbenannt", neu, alt={"name": alt}, neu={"name": neu})


def _kategorie_name_frei_pruefen(db, neu: str):
    """Darf eine Kategorie so heißen? (erlaubter Name, weder Kategorie noch Person gibt es schon)"""
    if not neu or neu in (SPENDENTOPF, DIREKT_VOM_KONTO, OHNE_KATEGORIE):
        raise Fehler(f"'{neu}' ist als Name nicht erlaubt.")
    if db.execute("SELECT 1 FROM kategorien WHERE name = ?", (neu,)).fetchone():
        raise Fehler(f"Die Kategorie '{neu}' gibt es schon.")
    if db.execute("SELECT 1 FROM personen WHERE name = ?", (neu,)).fetchone():
        raise Fehler(f"'{neu}' ist schon der Name einer Person – Personen und Kategorien brauchen verschiedene "
                     f"Namen (z. B. bei „Für wen“ im Fahrtenbuch).")


def _kategorie_namen_ersetzen(db, alt: str, neu: str):
    """Ersetzt den Kategorie-Namen an allen Stellen. Nur innerhalb von 'with schreiben(db)' aufrufen.
    Die REFERENCES-Regeln werden erst beim Speichern geprüft – so kann der Name an allen
    Stellen nacheinander geändert werden. Die Kategorie behält ihren Platz in der Reihenfolge."""
    db.execute("PRAGMA defer_foreign_keys = ON")
    db.execute("UPDATE kategorien SET name = ? WHERE name = ?", (neu, alt))
    for tabelle in ("anteile", "ausgaben", "einnahmen", "spenden", "fahrzeuge"):
        db.execute(f"UPDATE {tabelle} SET kategorie = ? WHERE kategorie = ?", (neu, alt))
    for tabelle in ("ausgaben", "einnahmen", "sonstige_fahrzeugkosten"):
        for z in db.execute(f"SELECT id, teile FROM {tabelle}").fetchall():
            teile = json.loads(z["teile"])
            if any(teil.get("kategorie") == alt for teil in teile):
                for teil in teile:
                    if teil.get("kategorie") == alt:
                        teil["kategorie"] = neu
                db.execute(f"UPDATE {tabelle} SET teile = ? WHERE id = ?",
                           (json.dumps(teile, ensure_ascii=False), z["id"]))
    for z in db.execute("SELECT id, mitfahrer FROM fahrten").fetchall():
        liste = json.loads(z["mitfahrer"])
        if alt in liste:
            db.execute("UPDATE fahrten SET mitfahrer = ? WHERE id = ?",
                       (json.dumps([neu if m == alt else m for m in liste], ensure_ascii=False), z["id"]))


def aktive_kategorien(db) -> list[str]:
    return [z["name"] for z in db.execute("SELECT name FROM kategorien WHERE aktiv = 1 AND name != ? ORDER BY rowid",
                                          (OHNE_KATEGORIE,))]


def anteil_setzen(db, person: str, kategorie: str, wert: int, gueltig_ab: str):
    """Neuer Anteil ab einem Monat. Gilt nie rückwirkend: der Monat muss offen sein."""
    anteile_setzen(db, [(person, kategorie, wert)], gueltig_ab)


def anteile_setzen(db, aenderungen: list[tuple[str, str, int]], gueltig_ab: str):
    """Mehrere Anteile ab einem Monat setzen – GANZ ODER GAR NICHT.
    aenderungen: [(Person, Kategorie, Wert), …]. Vorher wird probeweise durchgerechnet (siehe
    _probe_verteilung), damit keine schon eingetragene Ausgabe ohne Träger dasteht."""
    pruefe_offen(db, gueltig_ab)
    for _, kategorie, _ in aenderungen:
        _keine_fahrzeug_kategorie(db, kategorie)
    vorher, nachher = laden(db), laden(db)
    for person, kategorie, wert in aenderungen:
        nachher.anteile = [a for a in nachher.anteile
                           if (a.person, a.kategorie, a.gueltig_ab) != (person, kategorie, gueltig_ab)]
        nachher.anteile.append(Anteil(person, kategorie, wert, gueltig_ab))
    _probe_verteilung(vorher, nachher, "Die Änderung der Anteile")
    with schreiben(db):
        for person, kategorie, wert in aenderungen:
            alt = db.execute("SELECT wert FROM anteile WHERE person = ? AND kategorie = ? AND gueltig_ab = ?",
                             (person, kategorie, gueltig_ab)).fetchone()
            db.execute("INSERT OR REPLACE INTO anteile (person, kategorie, wert, gueltig_ab) VALUES (?, ?, ?, ?)", (person, kategorie, wert, gueltig_ab))
            _protokoll(db, "Anteil gesetzt", f"{person} / {kategorie} ab {gueltig_ab}",
                       alt["wert"] if alt else None, wert)


def anteil_loeschen(db, person: str, kategorie: str, gueltig_ab: str):
    """Nimmt eine Anteils-Änderung in einem offenen Monat zurück: dann gilt wieder der Wert davor
    (oder 0, wenn es keinen gab). Mit Probe wie beim Setzen."""
    pruefe_offen(db, gueltig_ab)
    zeile = db.execute("SELECT wert FROM anteile WHERE person = ? AND kategorie = ? AND gueltig_ab = ?",
                       (person, kategorie, gueltig_ab)).fetchone()
    if zeile is None:
        raise Fehler(f"Es gibt keinen Anteil {person} / {kategorie} ab {gueltig_ab}.")
    vorher, nachher = laden(db), laden(db)
    nachher.anteile = [a for a in nachher.anteile if (a.person, a.kategorie, a.gueltig_ab) != (person, kategorie, gueltig_ab)]
    _probe_verteilung(vorher, nachher, "Das Zurücknehmen des Anteils")
    with schreiben(db):
        db.execute("DELETE FROM anteile WHERE person = ? AND kategorie = ? AND gueltig_ab = ?",
                   (person, kategorie, gueltig_ab))
        _protokoll(db, "Anteil zurückgenommen", f"{person} / {kategorie} ab {gueltig_ab}", alt=zeile["wert"])


def anteile_in_offenen_monaten(db) -> list[dict]:
    """Anteils-Einträge, die ab einem offenen Monat gelten (nur die lassen sich zurücknehmen),
    jeweils mit dem Wert, der davor galt."""
    ergebnis = []
    for z in db.execute("SELECT * FROM anteile WHERE gueltig_ab >= ? ORDER BY gueltig_ab DESC, rowid DESC",
                        (offener_monat(db),)):
        davor = db.execute("SELECT wert FROM anteile WHERE person = ? AND kategorie = ? AND gueltig_ab < ? "
                           "ORDER BY gueltig_ab DESC LIMIT 1", (z["person"], z["kategorie"], z["gueltig_ab"])).fetchone()
        ergebnis.append({**dict(z), "davor": davor["wert"] if davor else None})
    return ergebnis


# =============================================================================
# 4. Einträge: Ausgaben, Einnahmen, Zahlungen, Spenden
# =============================================================================

def _keine_fahrzeug_kategorie(db, name: str):
    zeile = db.execute("SELECT name FROM fahrzeuge WHERE kategorie = ?", (name,)).fetchone()
    if zeile:
        raise Fehler(f"„{name}“ ist die Kategorie des Fahrzeugs {zeile['name']}. Kosten fürs Auto bitte auf der "
                     f"Fahrzeugseite eintragen (Tanken / Fixkosten / Sonstige Kosten) – sie werden dann nach "
                     f"Fahrtenbuch abgerechnet.")


def _kategorie_pruefen(db, name: str):
    zeile = db.execute("SELECT aktiv FROM kategorien WHERE name = ?", (name,)).fetchone()
    if zeile is None:
        raise Fehler(f"Unbekannte Kategorie '{name}'.")
    if not zeile["aktiv"]:
        raise Fehler(f"Die Kategorie '{name}' ist inaktiv.")


class StapelFehler(Fehler):
    """Fehler in einer oder mehreren Zeilen einer Eingabetabelle: {Zeilennummer (ab 0): Meldung}."""
    def __init__(self, zeilen: dict[int, str]):
        self.zeilen = zeilen
        super().__init__("; ".join(f"Zeile {i + 1}: {text}" for i, text in sorted(zeilen.items())))


LISTE_FUER = {Ausgabe: "ausgaben", Einnahme: "einnahmen", Zahlung: "zahlungen", Spende: "spenden"}


def _vorpruefen(db, e):
    """Prüfungen, die die Datenbank braucht (Monat offen, Kategorie aktiv, Konto offen)."""
    if not isinstance(e, tuple(LISTE_FUER)):
        raise Fehler(f"Unbekannte Eintragsart: {e!r}")
    if e.betrag == 0:
        raise Fehler("Der Betrag ist 0.")
    # Spende mit Minus = Auszahlung direkt vom Spenden-Unterkonto (niemand hat ausgelegt).
    if isinstance(e, Einnahme) and e.betrag < 0:
        raise Fehler("Einnahmen müssen positiv sein.")
    if isinstance(e, Ausgabe):
        pruefe_offen(db, e.monat)
        _kategorie_pruefen(db, e.kategorie)
        _pruefe_konto_offen(db, e.ausgelegt_von)
    else:
        pruefe_offen(db, monat_von(e.datum))
    if isinstance(e, Einnahme):
        _kategorie_pruefen(db, e.kategorie)
    if isinstance(e, Spende) and e.kategorie:
        if e.betrag > 0:
            raise Fehler("Eine Kategorie gibt es nur bei Auszahlungen aus Spenden.")
        if e.kategorie != OHNE_KATEGORIE:
            _kategorie_pruefen(db, e.kategorie)   # Fahrzeug-Kategorie erlaubt (seit v2.2, siehe unten)
    ganz_aus_spenden = (isinstance(e, Ausgabe) and len(e.teile) == 1
                        and isinstance(e.teile[0].verteilung, AusSpendentopf))
    if isinstance(e, Ausgabe) and e.kategorie == OHNE_KATEGORIE and not ganz_aus_spenden:
        raise Fehler("„Ohne Kategorie“ geht nur bei Spendenausgaben (der Spendentopf trägt alles). "
                     "Bitte eine Kategorie wählen.")
    if isinstance(e, (Ausgabe, Einnahme)) and not ganz_aus_spenden:
        # Fahrzeug-Kategorien sind das Etikett der Autoabrechnung (für die Statistik).
        # Autokosten laufen über die Fahrzeugseite, sonst würden sie am Fahrtenbuch vorbei verteilt.
        # Ausnahme (Daniel, 03.12.2026): Spendenausgaben, z. B. Reifen aus Spenden – da trägt der
        # Spendentopf alles, nach km wird nichts verteilt; die Kategorie dient nur der Statistik.
        _keine_fahrzeug_kategorie(db, e.kategorie)
    if isinstance(e, Zahlung):
        _pruefe_konto_offen(db, e.person)


def stapel_eintragen(db, eintraege: list) -> list[int]:
    """Trägt mehrere Einträge auf einmal ein – GANZ ODER GAR NICHT.
    Jede Zeile wird geprüft und probeweise mit allen vorherigen Zeilen durchgerechnet.
    Gibt es irgendwo einen Fehler, wird nichts gespeichert, und StapelFehler nennt
    jede fehlerhafte Zeile. Rückgabe: die Nummern der gespeicherten Einträge."""
    fehler: dict[int, str] = {}
    buch = laden(db)
    for i, e in enumerate(eintraege):
        try:
            _vorpruefen(db, e)
            vorher = _kopie(buch)                       # Stand vor dieser Zeile
            liste = getattr(buch, LISTE_FUER[type(e)])
            liste.append(e)
            try:
                alle_posten(buch)                       # probeweise durchrechnen
                _pruefe_geschlossene_konten(vorher, buch)
            except Fehler:
                liste.pop()                             # fehlerhafte Zeile wieder herausnehmen
                raise
        except Fehler as f:
            fehler[i] = str(f)
    if fehler:
        raise StapelFehler(fehler)
    with schreiben(db):
        return [_speichern(db, e) for e in eintraege]


def _kopie(buch: Kassenbuch) -> Kassenbuch:
    """Flache Kopie: neue Listen, dieselben Einträge (reicht zum Vergleichen der Kontostände)."""
    return Kassenbuch(list(buch.personen), list(buch.anteile), list(buch.ausgaben), list(buch.einnahmen),
                      list(buch.zahlungen), list(buch.spenden), list(buch.umbuchungen), buch.spendentopf_start,
                      list(buch.stornos))


def _speichern(db, e) -> int:
    if isinstance(e, Ausgabe):
        return _ausgabe_speichern(db, e)
    if isinstance(e, Einnahme):
        nr = db.execute("INSERT INTO einnahmen (datum, betrag, kategorie, von, teile, kommentar) "
                        "VALUES (?, ?, ?, ?, ?, ?)",
                        (e.datum.isoformat(), str(e.betrag), e.kategorie, e.von, "[]", e.kommentar)
                        ).lastrowid
        tabelle = "einnahmen"
    elif isinstance(e, Zahlung):
        nr = db.execute("INSERT INTO zahlungen (person, datum, betrag, notiz) VALUES (?, ?, ?, ?)",
                        (e.person, e.datum.isoformat(), str(e.betrag), e.notiz)).lastrowid
        tabelle = "zahlungen"
    else:
        nr = db.execute("INSERT INTO spenden (datum, betrag, spender, zweck, kategorie) VALUES (?, ?, ?, ?, ?)",
                        (e.datum.isoformat(), str(e.betrag), e.spender, e.zweck, e.kategorie or None)).lastrowid
        tabelle = "spenden"
    _protokoll(db, "eingetragen", f"{tabelle} #{nr}", neu=_zeile(db, tabelle, nr))
    return nr


def _pruefe_geschlossene_konten(vorher: Kassenbuch, nachher: Kassenbuch):
    """SICHERUNG: Ein neuer Eintrag darf kein geschlossenes Konto verändern."""
    geschlossen = [p.name for p in vorher.personen if p.endabgerechnet is not None]
    if not geschlossen:
        return
    alt, neu = kontostaende(vorher), kontostaende(nachher)
    for name in geschlossen:
        if alt[name] != neu[name]:
            raise Fehler(f"Dieser Eintrag würde das geschlossene Konto von {name} verändern.")


def ausgabe_eintragen(db, a: Ausgabe) -> int:
    return stapel_eintragen(db, [a])[0]


def einnahme_eintragen(db, e: Einnahme) -> int:
    return stapel_eintragen(db, [e])[0]


def zahlung_eintragen(db, z: Zahlung) -> int:
    return stapel_eintragen(db, [z])[0]


def spende_eintragen(db, s: Spende) -> int:
    return stapel_eintragen(db, [s])[0]


def _ausgabe_speichern(db, a: Ausgabe) -> int:
    """Nur intern – muss innerhalb eines schreiben()-Blocks aufgerufen werden."""
    nr = db.execute("INSERT INTO ausgaben (monat, betrag, ausgelegt_von, kategorie, teile, kommentar, datum) "
                    "VALUES (?, ?, ?, ?, ?, ?, ?)",
                    (a.monat, str(a.betrag), a.ausgelegt_von, a.kategorie, teile_zu_json(a.teile), a.kommentar,
                     a.datum.isoformat() if a.datum else None)).lastrowid
    _protokoll(db, "eingetragen", f"ausgaben #{nr}", neu=_zeile(db, "ausgaben", nr))
    return nr


def _umbuchung_speichern(db, u: Umbuchung) -> int:
    """Nur intern (z. B. beim Auszug) – muss innerhalb eines schreiben()-Blocks aufgerufen werden."""
    nr = db.execute("INSERT INTO umbuchungen (monat, von_konto, an_konto, betrag, text) VALUES (?, ?, ?, ?, ?)",
                    (u.monat, u.von_konto, u.an_konto, str(u.betrag), u.text)).lastrowid
    _protokoll(db, "eingetragen", f"umbuchungen #{nr}", neu=_zeile(db, "umbuchungen", nr))
    return nr


def eintrag_loeschen(db, tabelle: str, nr: int, grund: str):
    """Löscht einen Eintrag in einem offenen Monat. Der alte Inhalt bleibt im Protokoll erhalten."""
    if tabelle not in EINTRAGS_TABELLEN:
        raise Fehler(f"'{tabelle}' ist keine Eintrags-Tabelle.")
    alt = _zeile(db, tabelle, nr)
    if alt is None:
        raise Fehler(f"Eintrag {tabelle} #{nr} gibt es nicht.")
    pruefe_offen(db, alt["monat"] if "monat" in alt else alt["datum"][:7])
    if tabelle == "ausgaben":
        for z in db.execute("SELECT fahrzeug, ausgaben FROM auto_abrechnungen"):
            if nr in json.loads(z["ausgaben"]):
                raise Fehler(f"Diese Ausgabe gehört zur Autoabrechnung von {z['fahrzeug']}. "
                             f"Bitte die ganze Autoabrechnung aufheben.")
    with schreiben(db):
        db.execute(f"DELETE FROM {tabelle} WHERE id = ?", (nr,))
        db.execute("DELETE FROM kontobuch_haken WHERE tabelle = ? AND nr = ?", (tabelle, nr))
        _protokoll(db, "gelöscht", f"{tabelle} #{nr}", alt=alt, grund=grund)


def eintrag_aendern(db, tabelle: str, nr: int, neu) -> None:
    """Ändert einen Eintrag in einem OFFENEN Monat. Der neue Inhalt wird genauso geprüft und
    probeweise durchgerechnet wie ein neuer Eintrag. Kein Grund nötig – das Protokoll hält alt/neu fest."""
    if tabelle not in ("ausgaben", "einnahmen", "zahlungen", "spenden"):
        raise Fehler(f"'{tabelle}' kann nicht bearbeitet werden.")
    if LISTE_FUER.get(type(neu)) != tabelle:
        raise Fehler("Der neue Eintrag passt nicht zur Tabelle.")
    alt = _zeile(db, tabelle, nr)
    if alt is None:
        raise Fehler(f"Eintrag {tabelle} #{nr} gibt es nicht.")
    pruefe_offen(db, alt["monat"] if "monat" in alt else alt["datum"][:7])
    if tabelle == "ausgaben":
        for z in db.execute("SELECT fahrzeug, ausgaben FROM auto_abrechnungen"):
            if nr in json.loads(z["ausgaben"]):
                raise Fehler(f"Diese Ausgabe gehört zur Autoabrechnung von {z['fahrzeug']}.")
    _vorpruefen(db, neu)
    vorher = laden(db)
    nachher = laden(db)
    liste = getattr(nachher, tabelle)
    nummern = [z["id"] for z in db.execute(f"SELECT id FROM {tabelle} ORDER BY id")]
    liste[nummern.index(nr)] = neu                          # alten Eintrag durch den neuen ersetzen
    alle_posten(nachher)                                    # probeweise durchrechnen
    _pruefe_geschlossene_konten(vorher, nachher)
    with schreiben(db):
        if isinstance(neu, Ausgabe):
            db.execute("UPDATE ausgaben SET monat=?, betrag=?, ausgelegt_von=?, kategorie=?, teile=?, kommentar=?, "
                       "datum=? WHERE id=?", (neu.monat, str(neu.betrag), neu.ausgelegt_von, neu.kategorie,
                                              teile_zu_json(neu.teile), neu.kommentar,
                                              neu.datum.isoformat() if neu.datum else None, nr))
        elif isinstance(neu, Einnahme):
            db.execute("UPDATE einnahmen SET datum=?, betrag=?, kategorie=?, von=?, teile=?, kommentar=? WHERE id=?",
                       (neu.datum.isoformat(), str(neu.betrag), neu.kategorie, neu.von, "[]",
                        neu.kommentar, nr))
        elif isinstance(neu, Zahlung):
            db.execute("UPDATE zahlungen SET person=?, datum=?, betrag=?, notiz=? WHERE id=?",
                       (neu.person, neu.datum.isoformat(), str(neu.betrag), neu.notiz, nr))
        else:
            db.execute("UPDATE spenden SET datum=?, betrag=?, spender=?, zweck=?, kategorie=? WHERE id=?",
                       (neu.datum.isoformat(), str(neu.betrag), neu.spender, neu.zweck, neu.kategorie or None, nr))
        _protokoll(db, "geändert", f"{tabelle} #{nr}", alt=alt, neu=_zeile(db, tabelle, nr))


def eintrags_reihenfolge(db) -> dict[tuple[str, int], int]:
    """In welcher Reihenfolge wurde eingetragen? {(Tabelle, Nummer): laufende Nummer im Protokoll}.
    Damit lassen sich Einträge aus verschiedenen Tabellen (z. B. Zahlungen und Spenden in den
    Geldeingängen) gemeinsam nach „zuletzt eingetragen“ sortieren."""
    ergebnis = {}
    for z in db.execute("SELECT id, was FROM protokoll WHERE aktion = 'eingetragen' ORDER BY id"):
        tabelle, _, nr = z["was"].partition(" #")
        if nr.isdigit():
            ergebnis[(tabelle, int(nr))] = z["id"]
    return ergebnis


def eintraege_im_monat(db, tabelle: str, monat: str) -> list[dict]:
    """Alle gespeicherten Einträge einer Art in einem Monat (für die Liste unter der Eingabetabelle)."""
    if tabelle not in ("ausgaben", "einnahmen", "zahlungen", "spenden"):
        raise Fehler(f"'{tabelle}' ist keine Eintrags-Tabelle.")
    if tabelle == "ausgaben":
        sql = "SELECT * FROM ausgaben WHERE monat = ? ORDER BY id"
    else:
        sql = f"SELECT * FROM {tabelle} WHERE substr(datum, 1, 7) = ? ORDER BY datum, id"
    return [dict(z) for z in db.execute(sql, (monat,))]


# --- Kontobuch: die Bewegungen auf den beiden Revolut-Konten ------------------------------------
#
# Bei Revolut gibt es zwei Konten mit je eigenem Auszug:
#   Hauptkonto        – Zahlungen, Einnahmen, eingehende Spenden (alles landet erst hier)
#   Spenden-Unterkonto – Auszahlungen „direkt vom Konto“ (Spendenausgaben)
# Dazwischen schiebt der Kassenwart Geld hin und her (Überträge). Überträge ändern an keinem
# Kontostand etwas – sie sind nur da, damit beide Auszüge Zeile für Zeile verglichen werden können.

KONTEN = {"haupt": "Hauptkonto", "spenden": "Spenden-Unterkonto"}


def unterkonto_start(db) -> Fraction:
    """Was zum Start auf dem Spenden-Unterkonto lag (ohne Angabe: der Startwert des Spendentopfs)."""
    return Fraction(einstellung(db, "unterkonto_start", einstellung(db, "spendentopf_start", "0")))


def unterkonto_start_setzen(db, betrag: Fraction):
    with schreiben(db):
        alt = einstellung(db, "unterkonto_start")
        db.execute("INSERT OR REPLACE INTO einstellungen (schluessel, wert) VALUES ('unterkonto_start', ?)", (str(Fraction(betrag)),))
        _protokoll(db, "Startbestand Spenden-Unterkonto", "Einrichtung", alt, str(Fraction(betrag)))


def uebertrag_eintragen(db, datum: date, betrag: Fraction, notiz: str = "") -> int:
    """Übertrag zwischen den Revolut-Konten: + = Hauptkonto → Spenden-Unterkonto, − = zurück."""
    if betrag == 0:
        raise Fehler("Der Betrag ist 0.")
    pruefe_offen(db, monat_von(datum))
    with schreiben(db):
        nr = db.execute("INSERT INTO uebertraege (datum, betrag, notiz) VALUES (?, ?, ?)",
                        (datum.isoformat(), str(Fraction(betrag)), notiz)).lastrowid
        _protokoll(db, "eingetragen", f"uebertraege #{nr}", neu=_zeile(db, "uebertraege", nr))
    return nr


def uebertrag_loeschen(db, nr: int):
    alt = _zeile(db, "uebertraege", nr)
    if alt is None:
        raise Fehler(f"Übertrag #{nr} gibt es nicht.")
    pruefe_offen(db, alt["datum"][:7])
    with schreiben(db):
        db.execute("DELETE FROM uebertraege WHERE id = ?", (nr,))
        db.execute("DELETE FROM kontobuch_haken WHERE tabelle = 'uebertraege' AND nr = ?", (nr,))
        _protokoll(db, "gelöscht", f"uebertraege #{nr}", alt=alt)


def _kontobuch_zeilen(db) -> list[dict]:
    """Alle Bewegungen beider Konten (ohne Saldo), jede mit konto, tabelle, nr."""
    zeilen = []

    def zeile(konto, tabelle, nr, datum, wer, art, betrag, text):
        zeilen.append({"konto": konto, "tabelle": tabelle, "nr": nr, "datum": date.fromisoformat(datum),
                       "wer": wer, "art": art, "betrag": Fraction(betrag), "text": text})

    for z in db.execute("SELECT * FROM zahlungen"):
        zeile("haupt", "zahlungen", z["id"], z["datum"], z["person"], "Zahlung", z["betrag"], z["notiz"])
    for z in db.execute("SELECT * FROM einnahmen"):
        zeile("haupt", "einnahmen", z["id"], z["datum"], z["von"], "Einnahme", z["betrag"], z["kommentar"])
    for z in db.execute("SELECT * FROM spenden"):
        if Fraction(z["betrag"]) > 0:
            zeile("haupt", "spenden", z["id"], z["datum"], z["spender"] or "(anonym)", "Spende", z["betrag"], z["zweck"])
        else:
            zeile("spenden", "spenden", z["id"], z["datum"], "", "Auszahlung aus Spenden", z["betrag"],
                  " · ".join(t for t in (z["zweck"], z["kategorie"]) if t))
    for s in db.execute("SELECT * FROM stornos WHERE tabelle IN ('zahlungen', 'spenden', 'einnahmen')"):
        alt = _zeile(db, s["tabelle"], s["eintrag"])
        konto = "spenden" if s["tabelle"] == "spenden" and Fraction(alt["betrag"]) < 0 else "haupt"
        wer = alt.get("person") or alt.get("spender") or alt.get("von") or ""
        zeile(konto, "stornos", s["id"], s["datum"], wer, "Storno", -Fraction(alt["betrag"]),
              f"Storno vom {date.fromisoformat(alt['datum']):%d.%m.%Y}: {s['grund']}")
    for u in db.execute("SELECT * FROM uebertraege"):
        b = Fraction(u["betrag"])
        richtung = "Übertrag aufs Spenden-Unterkonto" if b > 0 else "Übertrag zurück aufs Hauptkonto"
        zeile("haupt", "uebertraege", u["id"], u["datum"], "", richtung, -b, u["notiz"])
        zeile("spenden", "uebertraege", u["id"], u["datum"], "", richtung, b, u["notiz"])
    return zeilen


def kontobuch(db, konto: str | None = None, monat: str | None = None) -> tuple[Fraction, list[dict]]:
    """Bewegungen nach Datum, mit Saldo nach jeder Zeile und ob sie abgehakt ist.
    konto: 'haupt', 'spenden' oder None (beide zusammen, dann ohne die Überträge – die heben sich auf).
    monat: nur dieser Monat; der Startbestand ist dann der Saldo am Ende des Vormonats.
    Rückgabe: (Startbestand, Zeilen)."""
    gesamt_start = (sum((Fraction(z["startsaldo"]) for z in db.execute("SELECT startsaldo FROM personen")), Fraction(0))
                    + Fraction(einstellung(db, "spendentopf_start", "0")))
    start = {None: gesamt_start, "spenden": unterkonto_start(db), "haupt": gesamt_start - unterkonto_start(db)}[konto]
    zeilen = [z for z in _kontobuch_zeilen(db)
              if (z["konto"] == konto if konto else z["tabelle"] != "uebertraege")]
    zeilen.sort(key=lambda z: z["datum"])                  # stabil: gleiche Tage in Eintragsreihenfolge
    haken = {(h["konto"], h["tabelle"], h["nr"]): (h["datum"], h["betrag"])
             for h in db.execute("SELECT * FROM kontobuch_haken")}
    saldo = start
    for z in zeilen:
        saldo += z["betrag"]
        z["saldo"] = saldo
        z["abgehakt"] = haken.get((z["konto"], z["tabelle"], z["nr"])) == (z["datum"].isoformat(), str(z["betrag"]))
    if monat:
        davor = [z for z in zeilen if monat_von(z["datum"]) < monat]
        start = davor[-1]["saldo"] if davor else start
        zeilen = [z for z in zeilen if monat_von(z["datum"]) == monat]
    return start, zeilen


def haken_setzen(db, konto: str, tabelle: str, nr: int, abgehakt: bool):
    """Abhakliste im Kontobuch. Gespeichert werden Datum und Betrag der Zeile: Ändern sie sich später,
    ist der Haken weg und die Zeile muss neu verglichen werden."""
    if not abgehakt:
        with schreiben(db):
            db.execute("DELETE FROM kontobuch_haken WHERE konto = ? AND tabelle = ? AND nr = ?", (konto, tabelle, nr))
        return
    passend = [z for z in _kontobuch_zeilen(db) if (z["konto"], z["tabelle"], z["nr"]) == (konto, tabelle, nr)]
    if not passend:
        raise Fehler("Diese Zeile gibt es im Kontobuch nicht (mehr).")
    z = passend[0]
    with schreiben(db):
        db.execute("INSERT OR REPLACE INTO kontobuch_haken (konto, tabelle, nr, datum, betrag) VALUES (?, ?, ?, ?, ?)",
                   (konto, tabelle, nr, z["datum"].isoformat(), str(z["betrag"])))


def offene_haken(db, monat: str) -> int:
    """Wie viele Zeilen beider Konten im Monat noch nicht abgehakt sind."""
    return sum(1 for k in KONTEN for z in kontobuch(db, k, monat)[1] if not z["abgehakt"])


def unterkonto_abgleich(db) -> tuple[Fraction, Fraction]:
    """(Soll, Ist) des Spenden-Unterkontos. Soll = Spendentopf laut Kassenbuch.
    Ist = Startbestand + Überträge + Auszahlungen direkt vom Konto. Der Unterschied muss noch übertragen werden."""
    start, zeilen = kontobuch(db, "spenden")
    ist = zeilen[-1]["saldo"] if zeilen else start
    return kontostaende(laden(db))[SPENDENTOPF], ist


def _zeile(db, tabelle: str, nr: int) -> dict | None:
    zeile = db.execute(f"SELECT * FROM {tabelle} WHERE id = ?", (nr,)).fetchone()
    return dict(zeile) if zeile else None


# =============================================================================
# 5. Teile <-> JSON-Text
# =============================================================================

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


# =============================================================================
# 6. Laden: aus der Datenbank wird ein Kassenbuch für logik.py
# =============================================================================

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


def storno_vorschau(db, tabelle: str, nr: int) -> tuple[dict, dict[str, Fraction]]:
    """Was ein Storno bewirken würde, OHNE es zu speichern: (alter Eintrag, {Konto: Änderung})."""
    alt, _, _, _, vorher, nachher = _storno_vorbereiten(db, tabelle, nr, "Vorschau")
    a, n = kontostaende(vorher), kontostaende(nachher)
    return alt, {k: n[k] - a[k] for k in n if n[k] != a[k]}


def storno_eintragen(db, tabelle: str, nr: int, grund: str) -> int:
    """Storniert einen Eintrag aus einem ABGESCHLOSSENEN Monat im offenen Monat (Plan Abschnitt 4).
    Einträge aus offenen Monaten werden stattdessen einfach gelöscht."""
    if not grund.strip():
        raise Fehler("Bitte einen Grund für das Storno angeben.")
    alt, alt_monat, monat, datum, _, _ = _storno_vorbereiten(db, tabelle, nr, grund)
    with schreiben(db):
        neu = db.execute("INSERT INTO stornos (monat, datum, tabelle, eintrag, grund) VALUES (?, ?, ?, ?, ?)",
                         (monat, datum.isoformat(), tabelle, nr, grund)).lastrowid
        _protokoll(db, "storniert", f"{tabelle} #{nr} (aus {alt_monat}) im Monat {monat}", alt=alt, grund=grund)
    return neu


def _storno_vorbereiten(db, tabelle: str, nr: int, grund: str):
    """Alle Prüfungen für ein Storno; rechnet es probeweise durch.
    Rückgabe: (alter Eintrag, sein Monat, Storno-Monat, Storno-Datum, Kassenbuch vorher, Kassenbuch nachher)."""
    if tabelle not in ("ausgaben", "einnahmen", "zahlungen", "spenden"):
        raise Fehler(f"'{tabelle}' kann nicht storniert werden.")
    alt = _zeile(db, tabelle, nr)
    if alt is None:
        raise Fehler(f"Eintrag {tabelle} #{nr} gibt es nicht.")
    alt_monat = alt["monat"] if "monat" in alt else alt["datum"][:7]
    letzter = letzter_abschluss(db)
    if letzter is None or alt_monat > letzter:
        raise Fehler("Der Monat dieses Eintrags ist noch offen – bitte einfach löschen statt stornieren.")
    if db.execute("SELECT 1 FROM stornos WHERE tabelle = ? AND eintrag = ?", (tabelle, nr)).fetchone():
        raise Fehler("Dieser Eintrag ist bereits storniert.")
    if tabelle == "ausgaben":
        for z in db.execute("SELECT fahrzeug, ausgaben FROM auto_abrechnungen"):
            if nr in json.loads(z["ausgaben"]):
                raise Fehler(f"Diese Ausgabe gehört zur Autoabrechnung von {z['fahrzeug']} und kann nicht "
                             f"einzeln storniert werden.")
    monat = offener_monat(db)
    heute = date.today()
    datum = heute if monat_von(heute) == monat else date(int(monat[:4]), int(monat[5:]), 1)
    vorher = laden(db)
    nachher = laden(db)
    original = {"ausgaben": nachher.ausgaben, "einnahmen": nachher.einnahmen,
                "zahlungen": nachher.zahlungen, "spenden": nachher.spenden}[tabelle]
    nummern = [z["id"] for z in db.execute(f"SELECT id FROM {tabelle} ORDER BY id")]
    nachher.stornos.append(Storno(monat, original[nummern.index(nr)], grund))
    alle_posten(nachher)                                    # probeweise durchrechnen
    _pruefe_geschlossene_konten(vorher, nachher)
    return alt, alt_monat, monat, datum, vorher, nachher


# =============================================================================
# Datensicherung
# =============================================================================

def sicherung_erstellen(db, ordner: str, anlass: str = "") -> str:
    """Kopiert die ganze Datenbank in eine neue Datei mit Datum und Uhrzeit im Namen.
    Nutzt die Sicherungsfunktion von SQLite, die auch bei geöffnetem Programm eine saubere Kopie macht."""
    from pathlib import Path
    Path(ordner).mkdir(parents=True, exist_ok=True)
    name = f"wg_kasse_{datetime.now():%Y-%m-%d_%H%M%S}{'_' + anlass if anlass else ''}.db"
    ziel_pfad = str(Path(ordner) / name)
    ziel = sqlite3.connect(ziel_pfad)
    try:
        db.backup(ziel)
    finally:
        ziel.close()
    return ziel_pfad


def stornierte(db) -> set[tuple[str, int]]:
    """Welche Einträge storniert sind: {(tabelle, nummer), …}"""
    return {(z["tabelle"], z["eintrag"]) for z in db.execute("SELECT tabelle, eintrag FROM stornos")}


# =============================================================================
# 7. Fahrzeuge und Autoabrechnung
# =============================================================================
# Sperr-Regel für Fahrzeugdaten: Was in einem bereits abgerechneten Zeitraum liegt,
# kann nicht mehr geändert werden. (Nicht der Monatsabschluss zählt hier, sondern die
# Autoabrechnung – Fahrten vom Januar dürfen also im März noch nachgetragen werden.)

def fahrzeug_anlegen(db, fz: Fahrzeug):
    """Legt ein Fahrzeug an. Gibt es seine Kategorie (z. B. „Auto (Micra)“) noch nicht, wird sie gleich mit
    angelegt. Eine vorhandene Kategorie geht nur, wenn sie noch nirgends benutzt wird – sonst würden
    schon eingetragene Ausgaben plötzlich als Autokosten gelten."""
    if not fz.name.strip() or not fz.kategorie.strip():
        raise Fehler("Bitte Name und Kategorie des Fahrzeugs angeben.")
    if fz.verschleiss_pro_km and not fz.halter:
        raise Fehler("Eine Verschleißpauschale braucht einen Halter.")
    if db.execute("SELECT 1 FROM fahrzeuge WHERE name = ?", (fz.name,)).fetchone():
        raise Fehler(f"Das Fahrzeug '{fz.name}' gibt es schon.")
    anderes = db.execute("SELECT name FROM fahrzeuge WHERE kategorie = ?", (fz.kategorie,)).fetchone()
    if anderes:
        raise Fehler(f"Die Kategorie '{fz.kategorie}' gehört schon zum Fahrzeug {anderes['name']}.")
    if fz.kategorie == OHNE_KATEGORIE:
        raise Fehler(f"'{fz.kategorie}' ist als Kategorie nicht erlaubt.")
    neue_kategorie = db.execute("SELECT 1 FROM kategorien WHERE name = ?", (fz.kategorie,)).fetchone() is None
    if not neue_kategorie:
        _kategorie_pruefen(db, fz.kategorie)
        benutzt = (db.execute("SELECT COUNT(*) FROM ausgaben WHERE kategorie = ?", (fz.kategorie,)).fetchone()[0]
                   + db.execute("SELECT COUNT(*) FROM einnahmen WHERE kategorie = ?", (fz.kategorie,)).fetchone()[0]
                   + db.execute("SELECT COUNT(*) FROM anteile WHERE kategorie = ? AND wert > 0",
                                (fz.kategorie,)).fetchone()[0])
        if benutzt:
            raise Fehler(f"Die Kategorie '{fz.kategorie}' wird schon für Ausgaben, Einnahmen oder Anteile benutzt. "
                         f"Bitte eine eigene Kategorie nehmen, z. B. „Auto ({fz.name})“.")
    with schreiben(db):
        if neue_kategorie:
            db.execute("INSERT INTO kategorien (name, aktiv) VALUES (?, 1)", (fz.kategorie,))
            _protokoll(db, "Kategorie angelegt", fz.kategorie, grund=f"für Fahrzeug {fz.name}")
        db.execute("INSERT INTO fahrzeuge (name, kategorie, km_start, halter, verschleiss_pro_km) VALUES (?, ?, ?, ?, ?)",
                   (fz.name, fz.kategorie, fz.km_start, fz.halter,
                    None if fz.verschleiss_pro_km is None else str(Fraction(fz.verschleiss_pro_km))))
        _protokoll(db, "Fahrzeug angelegt", fz.name,
                   neu={"kategorie": fz.kategorie, "km_start": fz.km_start, "halter": fz.halter,
                        "verschleiss_pro_km": None if fz.verschleiss_pro_km is None else str(fz.verschleiss_pro_km)})


def fahrzeug_entfernen(db, name: str):
    """Löscht ein Fahrzeug – nur solange dazu noch nichts eingetragen ist (wie bei Personen).
    Seine Kategorie bleibt (sie ist dann eine normale Kategorie und kann unter Anteile → Kategorien inaktiv gesetzt werden)."""
    if db.execute("SELECT 1 FROM fahrzeuge WHERE name = ?", (name,)).fetchone() is None:
        raise Fehler(f"Unbekanntes Fahrzeug '{name}'.")
    if not fahrzeug_loeschbar(db, name):
        raise Fehler(f"{name} hat schon Einträge und kann nicht mehr gelöscht werden.")
    with schreiben(db):
        db.execute("DELETE FROM fahrzeuge WHERE name = ?", (name,))
        _protokoll(db, "Fahrzeug gelöscht", name)


FAHRZEUG_TABELLEN = ("fahrten", "tankungen", "fixkosten", "sonstige_fahrzeugkosten", "auto_abrechnungen")


def fahrzeug_aendern(db, alt: str, neu: Fahrzeug) -> list[str]:
    """Ändert Name, Halter, Verschleißpauschale oder km-Stand zu Beginn eines Fahrzeugs – alles zusammen
    ganz oder gar nicht. 'neu' enthält die gewünschten Werte (die Kategorie in 'neu' wird nicht beachtet).
    Regeln:
      - Name: ändert sich in allen Fahrten, Tankungen, Kosten und Abrechnungen des Fahrzeugs. Heißt die
        Kategorie genau „Auto (alter Name)“, wird sie zu „Auto (neuer Name)“ (wenn es die noch nicht gibt).
        Texte schon gebuchter Ausgaben („Micra: Tanken …“) bleiben, wie sie waren.
      - Halter / Verschleiß: gelten ab der nächsten Abrechnung (für ihren ganzen Zeitraum); gebuchte
        Abrechnungen ändern sich nicht. Verschleiß geht nur mit Halter, Halter muss ein offenes Konto haben.
      - km-Stand zu Beginn: nur, solange es keine Fahrt gibt.
    Probe: Kein Kontostand darf sich ändern. Rückgabe: Liste der Änderungen (für die Meldung)."""
    z = db.execute("SELECT * FROM fahrzeuge WHERE name = ?", (alt,)).fetchone()
    if z is None:
        raise Fehler(f"Unbekanntes Fahrzeug '{alt}'.")
    name = neu.name.strip()
    verschleiss_alt = Fraction(z["verschleiss_pro_km"]) if z["verschleiss_pro_km"] else None
    verschleiss_neu = Fraction(neu.verschleiss_pro_km) if neu.verschleiss_pro_km else None
    halter_neu = neu.halter or None
    aenderungen, alt_werte, neu_werte = [], {}, {}

    if not name:
        raise Fehler("Das Fahrzeug braucht einen Namen.")
    if name != alt:
        if db.execute("SELECT 1 FROM fahrzeuge WHERE name = ?", (name,)).fetchone():
            raise Fehler(f"Das Fahrzeug '{name}' gibt es schon.")
        aenderungen.append(f"Name {alt} → {name}")
        alt_werte["name"], neu_werte["name"] = alt, name
    if halter_neu != z["halter"]:
        if halter_neu is not None:
            _person(db, halter_neu)
            _pruefe_konto_offen(db, halter_neu)
        aenderungen.append(f"Halter {z['halter'] or 'keiner'} → {halter_neu or 'keiner'}")
        alt_werte["halter"], neu_werte["halter"] = z["halter"], halter_neu
    if verschleiss_neu != verschleiss_alt:
        if verschleiss_neu is not None and verschleiss_neu < 0:
            raise Fehler("Die Verschleißpauschale kann nicht negativ sein.")
        aenderungen.append(f"Verschleiß {anzeigen(verschleiss_alt) if verschleiss_alt else 'keiner'} → "
                           f"{anzeigen(verschleiss_neu) if verschleiss_neu else 'keiner'} je km")
        alt_werte["verschleiss_pro_km"] = str(verschleiss_alt) if verschleiss_alt else None
        neu_werte["verschleiss_pro_km"] = str(verschleiss_neu) if verschleiss_neu else None
    if verschleiss_neu and not halter_neu:
        raise Fehler("Eine Verschleißpauschale braucht einen Halter.")
    if neu.km_start != z["km_start"]:
        if db.execute("SELECT 1 FROM fahrten WHERE fahrzeug = ?", (alt,)).fetchone():
            raise Fehler("Den km-Stand zu Beginn kann man nur ändern, solange noch keine Fahrt eingetragen ist.")
        if neu.km_start < 0:
            raise Fehler("Der km-Stand kann nicht negativ sein.")
        aenderungen.append(f"km-Stand zu Beginn {z['km_start']} → {neu.km_start}")
        alt_werte["km_start"], neu_werte["km_start"] = z["km_start"], neu.km_start

    # Kategorie wandert mit, wenn sie genau „Auto (alter Name)“ heißt und „Auto (neuer Name)“ frei ist
    kategorie_neu = None
    if name != alt and z["kategorie"] == f"Auto ({alt})":
        try:
            _kategorie_name_frei_pruefen(db, f"Auto ({name})")
            kategorie_neu = f"Auto ({name})"
            aenderungen.append(f"Kategorie {z['kategorie']} → {kategorie_neu}")
        except Fehler:
            aenderungen.append(f"Kategorie bleibt {z['kategorie']} (Auto ({name}) gibt es schon)")
    if not alt_werte:
        raise Fehler("Es wurde nichts geändert.")

    vorher = kontostaende(laden(db))
    with schreiben(db):
        db.execute("PRAGMA defer_foreign_keys = ON")       # REFERENCES erst beim Speichern prüfen (wie beim Umbenennen)
        db.execute("UPDATE fahrzeuge SET name = ?, halter = ?, verschleiss_pro_km = ?, km_start = ? WHERE name = ?",
                   (name, halter_neu, str(verschleiss_neu) if verschleiss_neu else None,
                    neu.km_start, alt))
        if name != alt:
            for tabelle in FAHRZEUG_TABELLEN:
                db.execute(f"UPDATE {tabelle} SET fahrzeug = ? WHERE fahrzeug = ?", (name, alt))
        if kategorie_neu:
            _kategorie_namen_ersetzen(db, z["kategorie"], kategorie_neu)
            _protokoll(db, "Kategorie umbenannt", kategorie_neu, alt={"name": z["kategorie"]},
                       neu={"name": kategorie_neu}, grund=f"Fahrzeug {alt} umbenannt")
        if kontostaende(laden(db)) != vorher:                  # Probe
            raise Fehler("Bei dieser Änderung würden sich Kontostände ändern – es wurde nichts geändert.")
        _protokoll(db, "Fahrzeug geändert", name, alt=alt_werte, neu=neu_werte)
    return aenderungen


def fahrzeug_loeschbar(db, name: str) -> bool:
    return not any(db.execute(f"SELECT 1 FROM {t} WHERE fahrzeug = ?", (name,)).fetchone()
                   for t in FAHRZEUG_TABELLEN)


def letzte_autoabrechnung(db, fahrzeug: str) -> dict | None:
    zeile = db.execute("SELECT * FROM auto_abrechnungen WHERE fahrzeug = ? ORDER BY bis DESC LIMIT 1",
                       (fahrzeug,)).fetchone()
    return dict(zeile) if zeile else None


def _pruefe_auto_offen(db, fahrzeug: str, monat: str):
    letzte = letzte_autoabrechnung(db, fahrzeug)
    if letzte and monat <= letzte["bis"]:
        raise Fehler(f"{fahrzeug}: Der Zeitraum bis {letzte['bis']} ist bereits abgerechnet.")


def auto_stapel_eintragen(db, fahrzeug: str, eintraege: list) -> list[int]:
    """Trägt Fahrten, Tankungen, Fixkosten oder sonstige Kosten eines Fahrzeugs ein – GANZ ODER GAR NICHT.
    Fehler werden pro Zeile gesammelt (StapelFehler), wie bei den Ausgaben."""
    fz, fahrten, *_ = auto_daten(db, fahrzeug)
    personen, kategorien = laden(db).personen, _alle_kategorien(db)
    fahrzeug_kategorien = fahrzeug_kategorien_liste(db)
    nicht_im_fahrtenbuch = {z["name"] for z in db.execute("SELECT name FROM kategorien WHERE fahrtenbuch = 0")}
    fehler: dict[int, str] = {}
    for i, e in enumerate(eintraege):
        try:
            if isinstance(e, Fahrt):
                _pruefe_auto_offen(db, fahrzeug, monat_von(e.datum))
                auto.pruefe_mitfahrer([e], personen, kategorien)
                for name in e.mitfahrer:
                    if name in fahrzeug_kategorien:
                        raise Fehler(f"'{name}' ist die Kategorie eines Fahrzeugs und kann kein Mitfahrer sein.")
                    if name in nicht_im_fahrtenbuch:
                        raise Fehler(f"„{name}“ ist im Fahrtenbuch nicht auswählbar (Anteile → Kategorien).")
                _pruefe_konto_offen(db, *e.mitfahrer)
                # REGEL (Daniel, 02.12.2026): Fahrten werden in der Reihenfolge des Papier-Fahrtenbuchs
                # eingetragen. Ein km-Stand, der nicht über dem letzten liegt, wird NICHT still als
                # frühere Fahrt einsortiert, sondern abgelehnt – meist ist es ein Tippfehler.
                letzter = max((f.km_ende for f in fahrten), default=fz.km_start)
                # REGEL (Daniel, 02.12.2026): Lücken im Fahrtenbuch werden abgelehnt – sonst würden
                # die fehlenden km still der nächsten Fahrt (oder niemandem) zugerechnet.
                if e.km_anfang is not None and e.km_anfang != letzter:
                    if e.km_anfang > letzter:
                        raise Fehler(f"Zwischen {letzter} und {e.km_anfang} fehlen {e.km_anfang - letzter} km im "
                                     f"Fahrtenbuch – bitte die fehlende Fahrt davor eintragen.")
                    raise Fehler(f"km-Stand am Anfang ({e.km_anfang}) liegt vor dem Ende der vorigen Fahrt "
                                 f"({letzter}) – Fahrten überschneiden sich. Bitte im Fahrtenbuch nachsehen.")
                if e.km_ende <= letzter:
                    wo = "der letzten eingetragenen Fahrt" if fahrten else "dem km-Stand vor der ersten Fahrt"
                    raise Fehler(f"km-Stand {e.km_ende} ist nicht größer als bei {wo} ({letzter}). "
                                 f"Bitte im Fahrtenbuch nachsehen – Fahrten in der Reihenfolge des Fahrtenbuchs eintragen.")
                auto.km_je_fahrt(fz, fahrten + [e])        # km-Stände und Datum passen zur ganzen Reihe
                fahrten.append(e)                          # die nächste Zeile wird gegen diese mitgeprüft
            elif isinstance(e, (Tankung, SonstigeKosten, Fixkosten)):
                if e.betrag <= 0:
                    raise Fehler("Der Betrag muss größer als 0 sein.")
                _pruefe_konto_offen(db, e.bezahlt_von)
                if e.bezahlt_von not in {p.name for p in personen}:
                    raise Fehler(f"Unbekannte Person '{e.bezahlt_von}'.")
                if isinstance(e, Fixkosten):
                    auto.anzahl_monate(e.gueltig_von, e.gueltig_bis)     # Zeitraum nicht leer
                    _pruefe_auto_offen(db, fahrzeug, e.gueltig_von)      # nicht in Abgerechnetes zurück
                else:
                    _pruefe_auto_offen(db, fahrzeug, monat_von(e.datum))
            else:
                raise Fehler(f"Unbekannte Eintragsart: {e!r}")
        except Fehler as f:
            fehler[i] = str(f)
    if fehler:
        raise StapelFehler(fehler)
    with schreiben(db):
        return [_auto_speichern(db, fahrzeug, e) for e in eintraege]


def _auto_speichern(db, fahrzeug: str, e) -> int:
    if isinstance(e, Fahrt):
        tabelle = "fahrten"
        nr = db.execute("INSERT INTO fahrten (fahrzeug, datum, km_ende, mitfahrer) VALUES (?, ?, ?, ?)",
                        (fahrzeug, e.datum.isoformat(), e.km_ende, json.dumps(e.mitfahrer, ensure_ascii=False))).lastrowid
    elif isinstance(e, Tankung):
        tabelle = "tankungen"
        nr = db.execute("INSERT INTO tankungen (fahrzeug, datum, betrag, bezahlt_von, kommentar) VALUES (?, ?, ?, ?, ?)",
                        (fahrzeug, e.datum.isoformat(), str(e.betrag), e.bezahlt_von, e.kommentar)).lastrowid
    elif isinstance(e, Fixkosten):
        tabelle = "fixkosten"
        nr = db.execute("INSERT INTO fixkosten (fahrzeug, bezeichnung, betrag, bezahlt_von, gueltig_von, gueltig_bis) "
                        "VALUES (?, ?, ?, ?, ?, ?)",
                        (fahrzeug, e.bezeichnung, str(e.betrag), e.bezahlt_von, e.gueltig_von, e.gueltig_bis)).lastrowid
    else:
        tabelle = "sonstige_fahrzeugkosten"
        nr = db.execute("INSERT INTO sonstige_fahrzeugkosten (fahrzeug, datum, betrag, bezahlt_von, bezeichnung, teile) "
                        "VALUES (?, ?, ?, ?, ?, ?)",
                        (fahrzeug, e.datum.isoformat(), str(e.betrag), e.bezahlt_von, e.bezeichnung, "[]")).lastrowid
    _protokoll(db, "eingetragen", f"{tabelle} #{nr}", neu=_zeile(db, tabelle, nr))
    return nr


def fahrt_eintragen(db, fahrzeug: str, f: Fahrt) -> int:
    return auto_stapel_eintragen(db, fahrzeug, [f])[0]


def tankung_eintragen(db, fahrzeug: str, t: Tankung) -> int:
    return auto_stapel_eintragen(db, fahrzeug, [t])[0]


def fixkosten_eintragen(db, fahrzeug: str, fk: Fixkosten) -> int:
    return auto_stapel_eintragen(db, fahrzeug, [fk])[0]


def sonstige_kosten_eintragen(db, fahrzeug: str, s: SonstigeKosten) -> int:
    return auto_stapel_eintragen(db, fahrzeug, [s])[0]


def auto_eintraege(db, fahrzeug: str, tabelle: str) -> list[dict]:
    """Gespeicherte Einträge einer Fahrzeug-Tabelle (für die Listen in der Oberfläche)."""
    if tabelle not in AUTO_TABELLEN:
        raise Fehler(f"'{tabelle}' ist keine Fahrzeug-Tabelle.")
    reihenfolge = "km_ende" if tabelle == "fahrten" else ("gueltig_von, id" if tabelle == "fixkosten" else "datum, id")
    return [dict(z) for z in db.execute(f"SELECT * FROM {tabelle} WHERE fahrzeug = ? ORDER BY {reihenfolge}", (fahrzeug,))]


AUTO_TABELLEN = ("fahrten", "tankungen", "fixkosten", "sonstige_fahrzeugkosten")


def auto_eintrag_loeschen(db, tabelle: str, nr: int, grund: str):
    if tabelle not in AUTO_TABELLEN:
        raise Fehler(f"'{tabelle}' ist keine Fahrzeug-Tabelle.")
    alt = _zeile(db, tabelle, nr)
    if alt is None:
        raise Fehler(f"Eintrag {tabelle} #{nr} gibt es nicht.")
    _pruefe_auto_offen(db, alt["fahrzeug"], alt["gueltig_von"] if tabelle == "fixkosten" else alt["datum"][:7])
    with schreiben(db):
        db.execute(f"DELETE FROM {tabelle} WHERE id = ?", (nr,))
        _protokoll(db, "gelöscht", f"{tabelle} #{nr}", alt=alt, grund=grund)


def fahrzeug_kategorien_liste(db) -> set[str]:
    """Kategorien, die als 'Etikett' eines Fahrzeugs dienen (z. B. 'Auto (Micra)') – keine Mitfahrer."""
    return {z["kategorie"] for z in db.execute("SELECT kategorie FROM fahrzeuge")}


def _alle_kategorien(db) -> list[str]:
    return [z["name"] for z in db.execute("SELECT name FROM kategorien WHERE name != ? ORDER BY rowid",
                                          (OHNE_KATEGORIE,))]


def auto_daten(db, fahrzeug: str):
    """Lädt alles zu einem Fahrzeug: (Fahrzeug, Fahrten, Tankungen, Fixkosten, sonstige Kosten)."""
    z = db.execute("SELECT * FROM fahrzeuge WHERE name = ?", (fahrzeug,)).fetchone()
    if z is None:
        raise Fehler(f"Unbekanntes Fahrzeug '{fahrzeug}'.")
    fz = Fahrzeug(z["name"], z["kategorie"], z["km_start"], z["halter"],
                  None if z["verschleiss_pro_km"] is None else Fraction(z["verschleiss_pro_km"]))
    fahrten = [Fahrt(date.fromisoformat(r["datum"]), r["km_ende"], json.loads(r["mitfahrer"]))
               for r in db.execute("SELECT * FROM fahrten WHERE fahrzeug = ? ORDER BY km_ende", (fahrzeug,))]
    tankungen = [Tankung(date.fromisoformat(r["datum"]), Fraction(r["betrag"]), r["bezahlt_von"], r["kommentar"])
                 for r in db.execute("SELECT * FROM tankungen WHERE fahrzeug = ? ORDER BY id", (fahrzeug,))]
    fixkosten = [Fixkosten(r["bezeichnung"], Fraction(r["betrag"]), r["bezahlt_von"], r["gueltig_von"], r["gueltig_bis"])
                 for r in db.execute("SELECT * FROM fixkosten WHERE fahrzeug = ? ORDER BY id", (fahrzeug,))]
    sonstige = [SonstigeKosten(date.fromisoformat(r["datum"]), Fraction(r["betrag"]), r["bezahlt_von"],
                               r["bezeichnung"])
                for r in db.execute("SELECT * FROM sonstige_fahrzeugkosten WHERE fahrzeug = ? ORDER BY id", (fahrzeug,))]
    return fz, fahrten, tankungen, fixkosten, sonstige


def auto_vorschau(db, fahrzeug: str, von: str, bis: str) -> auto.Autoabrechnung:
    """Rechnet die Abrechnung aus, OHNE etwas zu speichern."""
    fz, fahrten, tankungen, fixkosten, sonstige = auto_daten(db, fahrzeug)
    return auto.abrechnen(fz, fahrten, tankungen, fixkosten, sonstige,
                          laden(db).personen, _alle_kategorien(db), von, bis)


def auto_abrechnen(db, fahrzeug: str, von: str, bis: str) -> auto.Autoabrechnung:
    """Rechnet den Zeitraum eines Fahrzeugs ab und bucht die Ausgaben im Monat 'bis'."""
    return auto_abrechnen_mehrere(db, [fahrzeug], von, bis)[fahrzeug]


def auto_zeitraum_pruefen(db, fahrzeug: str, von: str, bis: str):
    """Zeiträume eines Fahrzeugs müssen lückenlos aufeinander folgen; der Buchungsmonat muss offen sein."""
    letzte = letzte_autoabrechnung(db, fahrzeug)
    if letzte and von != naechster_monat(letzte["bis"]):
        raise Fehler(f"{fahrzeug}: Die nächste Abrechnung muss am {naechster_monat(letzte['bis'])} beginnen.")
    auto.anzahl_monate(von, bis)                            # Zeitraum nicht leer
    try:
        pruefe_offen(db, bis)
    except Fehler as f:
        raise Fehler(f"{fahrzeug}: {f} Gebucht wird im Monat „bis“ – der muss offen sein. "
                     f"Bitte „bis“ auf {offener_monat(db)} oder später setzen.") from None


def auto_abrechnen_mehrere(db, fahrzeuge: list[str], von: str, bis: str) -> dict[str, auto.Autoabrechnung]:
    """Rechnet mehrere Fahrzeuge für denselben Zeitraum ab – GANZ ODER GAR NICHT.
    Gibt es bei einem Fahrzeug ein Problem, wird keines gebucht, und die Meldung nennt alle Probleme."""
    ergebnisse, fehler = {}, []
    for name in fahrzeuge:
        try:
            auto_zeitraum_pruefen(db, name, von, bis)
            ergebnisse[name] = auto_vorschau(db, name, von, bis)
        except Fehler as f:
            fehler.append(str(f) if str(f).startswith(name) else f"{name}: {f}")
    if fehler:
        raise Fehler(" · ".join(fehler))
    nachher = laden(db)
    for e in ergebnisse.values():
        nachher.ausgaben += e.ausgaben
    alle_posten(nachher)                                    # alles zusammen probeweise durchrechnen
    _pruefe_geschlossene_konten(laden(db), nachher)
    with schreiben(db):
        for name, e in ergebnisse.items():
            nummern = [_ausgabe_speichern(db, a) for a in e.ausgaben]
            db.execute("INSERT INTO auto_abrechnungen (fahrzeug, von, bis, ausgaben, erstellt_am) VALUES (?, ?, ?, ?, ?)",
                       (name, von, bis, json.dumps(nummern), datetime.now().isoformat(timespec="seconds")))
            _protokoll(db, "Autoabrechnung", f"{name} {von} bis {bis}",
                       neu={"ausgaben": nummern, "kostenpool": anzeigen(e.kostenpool), "gesamt_km": str(e.gesamt_km)})
    return ergebnisse


def auto_abrechnung_aufheben(db, fahrzeug: str, grund: str):
    """Macht die letzte Autoabrechnung rückgängig (z. B. weil eine Fahrt fehlte).
    Geht nur, solange ihr Buchungsmonat noch offen ist."""
    if not grund.strip():
        raise Fehler("Bitte einen Grund angeben.")
    letzte = letzte_autoabrechnung(db, fahrzeug)
    if letzte is None:
        raise Fehler(f"{fahrzeug} hat noch keine Abrechnung.")
    pruefe_offen(db, letzte["bis"])
    with schreiben(db):
        for nr in json.loads(letzte["ausgaben"]):
            alt = _zeile(db, "ausgaben", nr)
            db.execute("DELETE FROM ausgaben WHERE id = ?", (nr,))
            _protokoll(db, "gelöscht", f"ausgaben #{nr}", alt=alt, grund=grund)
        db.execute("DELETE FROM auto_abrechnungen WHERE id = ?", (letzte["id"],))
        _protokoll(db, "Autoabrechnung aufgehoben", f"{fahrzeug} {letzte['von']} bis {letzte['bis']}", grund=grund)
