"""
eintraege.py – Einträge speichern, ändern, löschen und stornieren: Ausgaben, Einnahmen, Zahlungen,
Spenden und Umbuchungen (Umbuchungen entstehen nur noch als Rundungsausgleich bei der Endabrechnung).
"""

import json
from datetime import date
from fractions import Fraction

from wg_kasse.logik import (
    alle_posten, Ausgabe, AusSpendentopf, Einnahme, Fehler, kontostaende, OHNE_KATEGORIE, Spende, Storno,
    Umbuchung, Zahlung,
)
from wg_kasse.monate import monat_von
from wg_kasse.datenbank.basis import (
    EINTRAGS_TABELLEN, letzter_abschluss, offener_monat, _protokoll, pruefe_offen, schreiben, _zeile,
)
from wg_kasse.datenbank.laden import _kopie, laden, teile_zu_json
from wg_kasse.datenbank.pruefen import (
    _kategorie_pruefen, _keine_fahrzeug_kategorie, _pruefe_geschlossene_konten, _pruefe_konto_offen,
)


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
    # Spende mit Minus = Auszahlung direkt vom Revolut-Konto (niemand hat ausgelegt).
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
            _kategorie_pruefen(db, e.kategorie)   # Fahrzeug-Kategorie erlaubt (siehe unten)
    ganz_aus_spenden = (isinstance(e, Ausgabe) and len(e.teile) == 1
                        and isinstance(e.teile[0].verteilung, AusSpendentopf))
    if isinstance(e, Ausgabe) and e.kategorie == OHNE_KATEGORIE and not ganz_aus_spenden:
        raise Fehler("„Ohne Kategorie“ geht nur bei Spendenausgaben (der Spendentopf trägt alles). "
                     "Bitte eine Kategorie wählen.")
    if isinstance(e, (Ausgabe, Einnahme)) and not ganz_aus_spenden:
        # Fahrzeug-Kategorien sind das Etikett der Autoabrechnung (für die Statistik).
        # Autokosten laufen über die Fahrzeugseite, sonst würden sie am Fahrtenbuch vorbei verteilt.
        # Ausnahme: Spendenausgaben, z. B. Reifen aus Spenden – da trägt der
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


def ausgabe_eintragen(db, a: Ausgabe) -> int:
    """Kurzform für einen Eintrag (für Tests und Skripte; die Oberfläche nimmt stapel_eintragen)."""
    return stapel_eintragen(db, [a])[0]


def einnahme_eintragen(db, e: Einnahme) -> int:
    """Kurzform für einen Eintrag (für Tests und Skripte; die Oberfläche nimmt stapel_eintragen)."""
    return stapel_eintragen(db, [e])[0]


def zahlung_eintragen(db, z: Zahlung) -> int:
    """Kurzform für einen Eintrag (für Tests und Skripte; die Oberfläche nimmt stapel_eintragen)."""
    return stapel_eintragen(db, [z])[0]


def spende_eintragen(db, s: Spende) -> int:
    """Kurzform für einen Eintrag (für Tests und Skripte; die Oberfläche nimmt stapel_eintragen)."""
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


def storno_vorschau(db, tabelle: str, nr: int) -> tuple[dict, dict[str, Fraction]]:
    """Was ein Storno bewirken würde, OHNE es zu speichern: (alter Eintrag, {Konto: Änderung})."""
    alt, _, _, _, vorher, nachher = _storno_vorbereiten(db, tabelle, nr, "Vorschau")
    a, n = kontostaende(vorher), kontostaende(nachher)
    return alt, {k: n[k] - a[k] for k in n if n[k] != a[k]}


def storno_eintragen(db, tabelle: str, nr: int, grund: str) -> int:
    """Storniert einen Eintrag aus einem ABGESCHLOSSENEN Monat im offenen Monat.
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


def stornierte(db) -> set[tuple[str, int]]:
    """Welche Einträge storniert sind: {(tabelle, nummer), …}"""
    return {(z["tabelle"], z["eintrag"]) for z in db.execute("SELECT tabelle, eintrag FROM stornos")}
