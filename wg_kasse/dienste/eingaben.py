"""
eingaben.py – Eingaben lesen: Was in den Tabellen eingetippt wurde (Text), wird geprüft und zu den
Formularen aus logik.py / auto.py. Dazu die Fehlerarten, die die API in Antwortcodes übersetzt.
"""

import re
from datetime import date
from fractions import Fraction

from wg_kasse import datenbank as dbm
from wg_kasse.auto import Fahrt, Fixkosten, SonstigeKosten, Tankung
from wg_kasse.logik import (
    Ausgabe, AusSpendentopf, DIREKT_VOM_KONTO, Einnahme, euro, Fehler, OHNE_KATEGORIE, Spende, Teil, Zahlung,
)

StapelFehler = dbm.StapelFehler          # Fehler in einzelnen Zeilen einer Eingabetabelle: .zeilen = {Nr: Text}

# Die vier Eingabemasken (Menü „Eintragen“)
MASKEN = ("ausgaben", "geldeingaenge", "spendeneinnahmen", "spendenausgaben")

# Teile der Fahrzeugseite (in der Adresse ?teil=…) -> Tabelle in der Datenbank.
# Nur „sonstige“ heißt in der Datenbank länger, weil die Tabelle nicht nach Fahrzeug aussieht.
TEIL_TABELLE = {"fahrten": "fahrten", "tankungen": "tankungen", "fixkosten": "fixkosten",
                "sonstige": "sonstige_fahrzeugkosten"}

MONATSWEISE = ("fahrten", "tankungen", "sonstige")   # nur Monat über der Tabelle, kein Datum pro Zeile


class NichtGefunden(Exception):
    """Etwas, das es nicht gibt (z. B. ein unbekanntes Bild) – die API antwortet mit 404."""


class FehlerMitFeldern(Fehler):
    """Mehrere Meldungen auf einmal, z. B. falsche Felder in der Anteile-Tabelle."""
    def __init__(self, meldungen: list[str], felder: list[str]):
        self.meldungen, self.felder = meldungen, felder
        super().__init__(" · ".join(meldungen))


def datum_lesen(text: str, monat: str) -> date:
    """'3' -> 3. des Monats, '3.1.' oder '03.01.2027' -> genaues Datum. Muss im Monat liegen."""
    jahr, mon = int(monat[:4]), int(monat[5:])
    t = text.strip()
    try:
        if re.fullmatch(r"\d{1,2}\.?", t):
            d = date(jahr, mon, int(t.rstrip(".")))
        elif m := re.fullmatch(r"(\d{1,2})\.(\d{1,2})\.?(\d{2}|\d{4})?", t):
            j = int(m[3]) if m[3] else jahr
            d = date(j + 2000 if j < 100 else j, int(m[2]), int(m[1]))
        else:
            d = date.fromisoformat(t)
    except ValueError:
        raise Fehler(f"'{text}' ist kein gültiges Datum.") from None
    if f"{d.year}-{d.month:02d}" != monat:
        raise Fehler(f"Das Datum {d:%d.%m.%Y} liegt nicht im Monat {monat}.")
    return d


def monat_pruefen(monat: str) -> str:
    if not re.fullmatch(r"\d{4}-(0[1-9]|1[0-2])", monat or ""):
        raise Fehler(f"'{monat}' ist kein Monat (Form JJJJ-MM).")
    return monat


def name_pruefen(name: str, was: str = "Name") -> str:
    """Namen von Personen und Fahrzeugen stehen in Adressen der API (/personen/Anna) – ohne '/'."""
    if "/" in name:
        raise Fehler(f"{was} „{name}“: bitte ohne Schrägstrich (/).")
    return name


def pflicht(z: dict, feld: str, name: str) -> str:
    if not str(z.get(feld) or "").strip():
        raise Fehler(f"Bitte '{name}' ausfüllen.")
    return str(z[feld]).strip()


def fuer_wen_felder(z: dict) -> list[str]:
    """Die Felder m1, m2, … m12 einer Zeile in der richtigen Reihenfolge (beliebig viele)."""
    return sorted((k for k in z if re.fullmatch(r"m\d+", k)), key=lambda k: int(k[1:]))


def eintrag_bauen(art: str, z: dict, monat: str, personen: list[str]):
    """Macht aus einer Zeile der Masken ein Formular aus logik.py:
    Ausgaben:         Person -> Ausgabe nach dem Schlüssel der Kategorie (Kategorie Pflicht)
    Geldeingänge:     Von wem = Person -> Zahlung · sonst -> Einnahme (Kategorie Pflicht)
    Spendeneinnahmen: -> Spende (Plus)
    Spendenausgaben:  Person -> Ausgabe 100 % Spendentopf (mit Tag) · „direkt vom Revolut-Konto“ -> Spende mit Minus
    Alles mit Tag (Geldeingänge, Spenden) hat den Tag als Pflichtfeld."""
    if art not in MASKEN:
        raise Fehler(f"Unbekannte Maske '{art}'.")
    betrag = euro(pflicht(z, "betrag", "Betrag"))
    kategorie = str(z.get("kategorie") or "").strip()
    kommentar = str(z.get("kommentar") or "").strip()
    if art == "ausgaben":
        # Minus ist erlaubt (z. B. Pfand zurück): die Person hat Geld für die WG BEKOMMEN – sie wird belastet,
        # alle mit Anteil an der Kategorie bekommen ihren Teil gutgeschrieben (genau umgekehrt wie eine Ausgabe).
        wer = pflicht(z, "wer", "Wer hat bezahlt")
        if wer == DIREKT_VOM_KONTO:
            raise Fehler("Was direkt vom Revolut-Konto (aus Spenden) bezahlt wurde, gehört unter Spendenausgaben.")
        if not kategorie:
            raise Fehler("Bitte 'Kategorie' ausfüllen.")
        return Ausgabe(monat, betrag, wer, kategorie, kommentar=kommentar)
    datum = datum_lesen(pflicht(z, "datum", "Tag"), monat)
    if art == "spendeneinnahmen":
        if betrag <= 0:
            raise Fehler("Eine Spende ist immer ein Plus. Was aus Spenden bezahlt wird, gehört unter Spendenausgaben.")
        return Spende(datum, betrag, str(z.get("spender") or "").strip(), str(z.get("zweck") or "").strip())
    if art == "spendenausgaben":
        if betrag <= 0:
            raise Fehler("Bitte den Betrag ohne Minus eintragen.")
        wer = pflicht(z, "wer", "Wer hat bezahlt")
        if wer == DIREKT_VOM_KONTO:
            return Spende(datum, -betrag, "", kommentar, kategorie)
        return Ausgabe(monat, betrag, wer, kategorie or OHNE_KATEGORIE,
                       [Teil(AusSpendentopf(), prozent=Fraction(100))], kommentar=kommentar, datum=datum)
    if str(z.get("spende") or "").strip() not in ("", "nein"):      # Feld einer alten Maske – nicht still umdeuten
        raise Fehler("Spenden gehören unter Spendeneinnahmen.")
    von, notiz = str(z.get("von") or "").strip(), str(z.get("notiz") or "").strip()
    if not von:
        raise Fehler("Bitte 'Von wem' ausfüllen. (Anonyme Spenden gehören unter Spendeneinnahmen.)")
    person = next((p for p in personen if p.casefold() == von.casefold()), None)
    if person:
        if kategorie:
            raise Fehler(f"{person} ist eine Person, das ist eine Zahlung – die hat keine Kategorie.")
        return Zahlung(person, datum, betrag, notiz)
    if not kategorie:
        raise Fehler(f"„{von}“ ist keine Person, also eine Einnahme: bitte die Kategorie wählen, "
                     f"nach deren Schlüssel sie gutgeschrieben wird.")
    return Einnahme(datum, betrag, kategorie, von, notiz)


def auto_eintrag_bauen(teil: str, z: dict, monat: str = ""):
    """Macht aus einer Zeile der Fahrzeug-Tabellen ein Formular aus auto.py.
    Fahrten, Tankungen und sonstige Kosten haben kein eigenes Datum: Sie gehören zu dem Monat, der über
    der Tabelle gewählt ist (gespeichert wird der 1. des Monats)."""
    if teil in MONATSWEISE:
        if not re.fullmatch(r"\d{4}-\d{2}", monat or ""):
            raise Fehler("Bitte oben den Monat wählen.")
        erster = date(int(monat[:4]), int(monat[5:]), 1)
    if teil == "fahrten":
        km = pflicht(z, "km_ende", "km-Stand Ende")
        if not km.isdigit():
            raise Fehler(f"'{km}' ist kein km-Stand (nur Ziffern).")
        anfang = str(z.get("km_anfang") or "").strip()          # leer = automatisch (Ende der vorigen Fahrt)
        if anfang and not anfang.isdigit():
            raise Fehler(f"'{anfang}' ist kein km-Stand (nur Ziffern).")
        mitfahrer = [str(z[m]).strip() for m in fuer_wen_felder(z) if str(z[m] or "").strip()]
        if not mitfahrer:
            raise Fehler("Bitte bei „Für wen“ mindestens einen Eintrag wählen.")
        if len(set(mitfahrer)) < len(mitfahrer):
            raise Fehler("Bei „Für wen“ steht jemand doppelt.")
        return Fahrt(erster, int(km), mitfahrer, int(anfang) if anfang else None)
    betrag = euro(pflicht(z, "betrag", "Betrag"))
    if teil == "tankungen":
        return Tankung(erster, betrag, pflicht(z, "bezahlt_von", "Bezahlt von"), str(z.get("kommentar") or "").strip())
    if teil == "fixkosten":
        return Fixkosten(pflicht(z, "bezeichnung", "Bezeichnung"), betrag, pflicht(z, "bezahlt_von", "Bezahlt von"),
                         pflicht(z, "gueltig_von", "gültig von"), pflicht(z, "gueltig_bis", "gültig bis"))
    if teil == "sonstige":
        return SonstigeKosten(erster, betrag,
                              pflicht(z, "bezahlt_von", "Bezahlt von"), pflicht(z, "bezeichnung", "Bezeichnung"))
    raise Fehler(f"Unbekannter Teil '{teil}'.")
