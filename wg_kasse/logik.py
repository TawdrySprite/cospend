"""
logik.py – Die Rechenregeln von CoSpend.

Diese Datei enthält NUR Rechenregeln. Kein Speichern, keine Oberfläche.
Wer prüfen will, ob das Programm richtig rechnet, muss nur diese Datei lesen.

GRUNDIDEE
---------
Jeder Eintrag (Ausgabe, Einnahme, Zahlung, Spende) wird in "Posten" zerlegt.
Ein Posten sagt: "Konto X bekommt Betrag Y."
    positiv  = Gutschrift  (z. B. ich habe etwas ausgelegt)
    negativ  = Belastung   (z. B. mein Anteil am Einkauf)
Ein Konto ist entweder eine Person oder der Spendentopf.

    Kontostand = Startwert + Summe aller Posten dieses Kontos     (Plan 3.2 / 3.3)

Alle Beträge sind exakte Brüche (Fraction). 100 € / 3 bleibt also genau 100/3.
Gerundet wird nur bei der Anzeige.                                  (Plan 3.4)
"""

import re
from dataclasses import dataclass, field
from datetime import date
from decimal import Decimal, ROUND_HALF_UP
from fractions import Fraction

SPENDENTOPF = "Spendentopf"
# Platzhalter-Kategorie für Spendenausgaben, die in keine Kategorie passen (zählen in keiner Statistik).
OHNE_KATEGORIE = "(ohne Kategorie)"
# Auswahl bei „Wer hat bezahlt“: Geld ging direkt vom Spenden-Unterkonto weg, niemand hat ausgelegt
# (niemand bekommt etwas erstattet, nur der Spendentopf wird kleiner).
DIREKT_VOM_KONTO = "Spendenkonto (direkt)"


class Fehler(ValueError):
    """Ein Eingabefehler, den der Kassenwart beheben muss (mit verständlicher Meldung)."""


# =============================================================================
# 1. Geldbeträge und Monate
# =============================================================================

def euro(wert, nur_cent: bool = True) -> Fraction:
    """Macht aus '12,34', '12.34', '1.234,56' oder 12 einen exakten Betrag.
    nur_cent=True (Normalfall): höchstens 2 Nachkommastellen. So wird '1.234' (gemeint: tausend…)
    nicht still als 1,234 € gelesen, sondern abgelehnt. Nur z. B. die Verschleißpauschale
    (0,035 €/km) darf feiner sein: nur_cent=False."""
    if isinstance(wert, Fraction):
        return wert
    if isinstance(wert, int):
        return Fraction(wert)
    if isinstance(wert, float):
        # Kommazahlen vom Typ float sind im Computer ungenau (0.1 + 0.2 != 0.3).
        raise Fehler("Beträge bitte als Text angeben, z. B. euro('12,34').")
    text = str(wert).strip().replace("€", "").replace(" ", "").replace("−", "-")
    if "," in text:                       # deutsche Schreibweise: 1.234,56
        text = text.replace(".", "").replace(",", ".")
    # Erlaubt sind nur Ziffern, ein Vorzeichen und ein Dezimalpunkt – kein '1e3', 'NaN', 'Infinity'
    if not re.fullmatch(r"[+-]?(\d+\.?\d*|\.\d+)", text):
        raise Fehler(f"'{wert}' ist kein gültiger Betrag.")
    betrag = Fraction(Decimal(text))
    if nur_cent and (betrag * 100).denominator != 1:
        raise Fehler(f"'{wert}' hat mehr als zwei Nachkommastellen. Tausender bitte als „1.234,00“ "
                     f"oder „1234“ schreiben.")
    return betrag


def anzeigen(betrag: Fraction) -> str:
    """Rundet NUR für die Anzeige auf 2 Nachkommastellen: 100/3 -> '33,33 €'."""
    dezimal = Decimal(betrag.numerator) / Decimal(betrag.denominator)
    gerundet = dezimal.quantize(Decimal("0.01"), rounding=ROUND_HALF_UP)
    text = f"{gerundet:,.2f}"                                  # 1,234.56
    text = text.replace(",", "X").replace(".", ",").replace("X", ".")  # 1.234,56
    return f"{text} €"


def monat_von(datum: date) -> str:
    """date(2027, 3, 15) -> '2027-03'. Monate sind Texte im Format JJJJ-MM,
    dadurch lassen sie sich einfach vergleichen: '2027-03' < '2027-11'."""
    return f"{datum.year}-{datum.month:02d}"


def naechster_monat(monat: str) -> str:
    """'2027-12' -> '2028-01'."""
    jahr, mon = int(monat[:4]), int(monat[5:])
    return f"{jahr + 1}-01" if mon == 12 else f"{jahr}-{mon + 1:02d}"


# =============================================================================
# 2. Die Daten (was der Kassenwart einträgt)
# =============================================================================

@dataclass
class Person:
    name: str
    startsaldo: Fraction = Fraction(0)
    eingezogen: str = "0000-01"          # erster Monat, in dem sie bei Schlüsseln mitzählt
    ausgezogen: str | None = None        # letzter Monat, in dem sie mitzählt (None = wohnt hier)
    endabgerechnet: str | None = None    # Monat, in dem ihr Konto geschlossen wurde (None = Konto offen)

    def wohnt_im(self, monat: str) -> bool:
        return self.eingezogen <= monat and (self.ausgezogen is None or monat <= self.ausgezogen)


@dataclass
class Anteil:
    """Person zahlt in Kategorie 'wert' Anteile (0–100), ab Monat 'gueltig_ab'."""
    person: str
    kategorie: str
    wert: int
    gueltig_ab: str


# --- Verteilungsarten: wer trägt einen (Teil-)Betrag? -----------------------
# Von Hand aufteilen gibt es seit v1.1 nicht mehr (Daniel: Sonderfälle als mehrere Zeilen eintragen).
# Diese drei Arten erzeugt das Programm selbst:
#   NachSchluessel  – der Normalfall (jede Ausgabe ohne Teile)
#   AusSpendentopf  – Haken „aus Spenden erstatten“
#   NachGewichten   – Autoabrechnung: Kosten nach gefahrenen km

@dataclass
class NachSchluessel:
    """Nach den Anteilen der Personen in einer Kategorie."""
    kategorie: str

@dataclass
class NachGewichten:
    """Im Verhältnis von Zahlen, z. B. gefahrene km (nur Autoabrechnung)."""
    gewichte: dict[str, Fraction]

@dataclass
class AusSpendentopf:
    """Der Spendentopf trägt den Betrag."""


@dataclass
class Teil:
    """Ein Stück einer Ausgabe: entweder 'prozent' ODER 'betrag' angeben."""
    verteilung: NachSchluessel | NachGewichten | AusSpendentopf
    prozent: Fraction | None = None
    betrag: Fraction | None = None


@dataclass
class Ausgabe:
    """Eine Person hat etwas ausgelegt.
    Ohne 'teile' (Normalfall) wird der ganze Betrag nach dem Schlüssel der Kategorie verteilt.
    'teile' setzt nur das Programm: „aus Spenden erstatten“ oder die Autoabrechnung."""
    monat: str
    betrag: Fraction
    ausgelegt_von: str
    kategorie: str
    teile: list[Teil] = field(default_factory=list)
    kommentar: str = ""
    datum: date | None = None        # nur bei Spendenausgaben (Tag laut Beleg); rechnet nicht mit


@dataclass
class Einnahme:
    """Geld kommt aufs Revolut-Konto, ohne Zahler aus der WG (z. B. Erstattung der GmbH).
    Wird als Gutschrift verteilt – genau wie eine Ausgabe, nur andersherum."""
    datum: date
    betrag: Fraction
    kategorie: str
    von: str = ""
    kommentar: str = ""


@dataclass
class Zahlung:
    """Geld zwischen Person und Revolut-Konto: + eingezahlt, − erstattet."""
    person: str
    datum: date
    betrag: Fraction
    notiz: str = ""


@dataclass
class Spende:
    """Plus = Spende eingegangen. Minus = Auszahlung direkt vom Spenden-Unterkonto
    (erscheint unter „Spendenausgaben“, optional mit Kategorie für die Statistik)."""
    datum: date
    betrag: Fraction
    spender: str = ""
    zweck: str = ""
    kategorie: str = ""


@dataclass
class Umbuchung:
    """Verschiebt einen Betrag zwischen zwei Konten (Person oder Spendentopf).
    Kein Geld fließt über Revolut. Wird z. B. beim Auszug für den Rest unter 1 Cent genutzt."""
    monat: str
    von_konto: str
    an_konto: str
    betrag: Fraction
    text: str = ""


@dataclass
class Storno:
    """Macht einen Eintrag aus einem abgeschlossenen Monat rückgängig – EXAKT mit denselben
    Beträgen und Anteilen wie damals (die Anteile vergangener Monate sind ja gesperrt).
    Gebucht wird im Monat 'monat' (dem offenen Monat)."""
    monat: str
    original: "Ausgabe | Einnahme | Zahlung | Spende"
    grund: str = ""


@dataclass
class Kassenbuch:
    """Alles, was eingetragen wurde."""
    personen: list[Person] = field(default_factory=list)
    anteile: list[Anteil] = field(default_factory=list)
    ausgaben: list[Ausgabe] = field(default_factory=list)
    einnahmen: list[Einnahme] = field(default_factory=list)
    zahlungen: list[Zahlung] = field(default_factory=list)
    spenden: list[Spende] = field(default_factory=list)
    umbuchungen: list[Umbuchung] = field(default_factory=list)
    spendentopf_start: Fraction = Fraction(0)
    stornos: list[Storno] = field(default_factory=list)


@dataclass
class Posten:
    """Eine einzelne Gutschrift (+) oder Belastung (−) auf einem Konto."""
    konto: str
    betrag: Fraction
    monat: str
    art: str            # "ausgelegt", "Kostenanteil", "Einnahme", "Zahlung", "Spende", "Umbuchung"
    kategorie: str = ""
    text: str = ""


# =============================================================================
# 3. Rechenregeln
# =============================================================================

def verteile(betrag: Fraction, gewichte: dict[str, Fraction]) -> dict[str, Fraction]:
    """REGEL 3.1: Anteil = Betrag × eigenes Gewicht ÷ Summe aller Gewichte.
    Beispiel: 40 € bei Gewichten 100/50/50  ->  20 € / 10 € / 10 €."""
    for name, gewicht in gewichte.items():
        if gewicht < 0:
            raise Fehler(f"Negatives Gewicht bei {name}.")
    summe = sum(gewichte.values(), Fraction(0))
    if summe == 0:
        raise Fehler("Niemand hat einen Anteil – der Betrag kann nicht verteilt werden.")
    return {name: betrag * Fraction(g) / summe for name, g in gewichte.items() if g != 0}


def gueltige_anteile(buch: Kassenbuch, kategorie: str, monat: str) -> dict[str, Fraction]:
    """Die Anteile aller Personen in einer Kategorie, wie sie in 'monat' gelten.
    Pro Person zählt der neueste Eintrag, der nicht nach 'monat' beginnt.
    Wer in dem Monat nicht (mehr) hier wohnt, zählt nicht mit."""
    ergebnis = {}
    for person in buch.personen:
        if not person.wohnt_im(monat):
            continue
        passende = [a for a in buch.anteile
                    if a.person == person.name and a.kategorie == kategorie and a.gueltig_ab <= monat]
        if passende:
            neuester = max(passende, key=lambda a: a.gueltig_ab)
            ergebnis[person.name] = Fraction(neuester.wert)
    return ergebnis


def teilbetraege(gesamt: Fraction, teile: list[Teil]) -> list[tuple[Teil, Fraction]]:
    """Rechnet Prozent-Angaben in Beträge um und prüft: Teile zusammen = Gesamtbetrag."""
    ergebnis = []
    for teil in teile:
        if (teil.prozent is None) == (teil.betrag is None):
            raise Fehler("Jeder Teil braucht entweder Prozent oder Betrag (nicht beides).")
        if teil.prozent is not None:
            ergebnis.append((teil, gesamt * Fraction(teil.prozent) / 100))
        else:
            ergebnis.append((teil, teil.betrag))
    summe = sum((b for _, b in ergebnis), Fraction(0))
    if summe != gesamt:
        raise Fehler(f"Die Teile ergeben {anzeigen(summe)}, der Betrag ist aber {anzeigen(gesamt)}.")
    return ergebnis


def traeger(verteilung, betrag: Fraction, buch: Kassenbuch, monat: str) -> dict[str, Fraction]:
    """Wer trägt wie viel von 'betrag'? Ergebnis: {Konto: Betrag}."""
    if isinstance(verteilung, NachSchluessel):
        anteile = gueltige_anteile(buch, verteilung.kategorie, monat)
        if sum(anteile.values(), Fraction(0)) == 0:
            raise Fehler(f"In der Kategorie '{verteilung.kategorie}' hat im Monat {monat} "
                         f"niemand einen Anteil über 0.")
        return verteile(betrag, anteile)
    if isinstance(verteilung, NachGewichten):
        return verteile(betrag, verteilung.gewichte)
    if isinstance(verteilung, AusSpendentopf):
        return {SPENDENTOPF: betrag}
    raise Fehler(f"Unbekannte Verteilungsart: {verteilung!r}")


def standard_teile(kategorie: str, teile: list[Teil]) -> list[Teil]:
    """Ohne Angabe von Teilen: 100 % nach dem Schlüssel der Kategorie."""
    return teile or [Teil(NachSchluessel(kategorie), prozent=Fraction(100))]


# --- Aus jedem Eintrag werden Posten ----------------------------------------

def posten_aus_ausgabe(a: Ausgabe, buch: Kassenbuch) -> list[Posten]:
    # Wer ausgelegt hat, bekommt den ganzen Betrag gutgeschrieben ...
    posten = [Posten(a.ausgelegt_von, a.betrag, a.monat, "ausgelegt", a.kategorie, a.kommentar)]
    # ... und jeder Kostenträger wird mit seinem Anteil belastet.
    herkunft = f"{a.kommentar or a.kategorie} – {a.ausgelegt_von} hat {anzeigen(a.betrag)} bezahlt"
    for teil, teilbetrag in teilbetraege(a.betrag, standard_teile(a.kategorie, a.teile)):
        for konto, anteil in traeger(teil.verteilung, teilbetrag, buch, a.monat).items():
            posten.append(Posten(konto, -anteil, a.monat, "Kostenanteil", a.kategorie, herkunft))
    return posten


def posten_aus_einnahme(e: Einnahme, buch: Kassenbuch) -> list[Posten]:
    monat = monat_von(e.datum)
    posten = []
    # Eine Einnahme wird immer nach dem Schlüssel ihrer Kategorie gutgeschrieben.
    for konto, anteil in traeger(NachSchluessel(e.kategorie), e.betrag, buch, monat).items():
        posten.append(Posten(konto, anteil, monat, "Einnahme", e.kategorie, e.kommentar))
    return posten


def posten_aus_zahlung(z: Zahlung) -> list[Posten]:
    return [Posten(z.person, z.betrag, monat_von(z.datum), "Zahlung", "", z.notiz)]


def posten_aus_spende(s: Spende) -> list[Posten]:
    # Minus = Auszahlung direkt vom Spenden-Unterkonto: der Spendentopf wird kleiner,
    # und (siehe erwarteter_revolut_stand) das Revolut-Konto genauso.
    art = "Spende" if s.betrag > 0 else "Auszahlung aus Spenden"
    return [Posten(SPENDENTOPF, s.betrag, monat_von(s.datum), art, s.kategorie, s.zweck)]


def posten_aus_umbuchung(u: Umbuchung) -> list[Posten]:
    # Ein Konto gibt ab, das andere bekommt dazu: zusammen genau 0.
    return [Posten(u.von_konto, -u.betrag, u.monat, "Umbuchung", "", u.text),
            Posten(u.an_konto, u.betrag, u.monat, "Umbuchung", "", u.text)]


def posten_eines_eintrags(e, buch: Kassenbuch) -> list[Posten]:
    if isinstance(e, Ausgabe):
        return posten_aus_ausgabe(e, buch)
    if isinstance(e, Einnahme):
        return posten_aus_einnahme(e, buch)
    if isinstance(e, Zahlung):
        return posten_aus_zahlung(e)
    if isinstance(e, Spende):
        return posten_aus_spende(e)
    raise Fehler(f"Dieser Eintrag kann nicht storniert werden: {e!r}")


def posten_aus_storno(s: Storno, buch: Kassenbuch) -> list[Posten]:
    # Dieselben Posten wie der ursprüngliche Eintrag, nur mit umgekehrtem Vorzeichen.
    return [Posten(p.konto, -p.betrag, s.monat, "Storno", p.kategorie, f"Storno ({p.art} {p.monat}): {s.grund}")
            for p in posten_eines_eintrags(s.original, buch)]


# =============================================================================
# 4. Eingaben prüfen
# =============================================================================

def pruefe_eingaben(buch: Kassenbuch) -> None:
    """Findet Tippfehler und Unstimmigkeiten, bevor gerechnet wird."""
    namen = [p.name for p in buch.personen]
    if len(namen) != len(set(namen)):
        raise Fehler("Ein Name kommt bei den Personen doppelt vor.")
    bekannt = set(namen)

    def person_pruefen(name: str, wo: str):
        if name not in bekannt:
            raise Fehler(f"Unbekannte Person '{name}' ({wo}).")

    gesehen = set()
    for a in buch.anteile:
        person_pruefen(a.person, "bei den Anteilen")
        if not 0 <= a.wert <= 100:
            raise Fehler(f"Anteil {a.wert} bei {a.person}/{a.kategorie} liegt nicht zwischen 0 und 100.")
        schluessel = (a.person, a.kategorie, a.gueltig_ab)
        if schluessel in gesehen:
            raise Fehler(f"{a.person} hat für '{a.kategorie}' ab {a.gueltig_ab} zwei Anteile.")
        gesehen.add(schluessel)

    def teile_pruefen(teile: list[Teil], wo: str):
        for teil in teile:
            v = teil.verteilung
            namen_im_teil = v.gewichte if isinstance(v, NachGewichten) else []
            for name in namen_im_teil:
                person_pruefen(name, wo)

    for a in buch.ausgaben:
        person_pruefen(a.ausgelegt_von, f"Ausgabe '{a.kommentar or a.kategorie}'")
        teile_pruefen(a.teile, f"Ausgabe '{a.kommentar or a.kategorie}'")

    for z in buch.zahlungen:
        person_pruefen(z.person, f"Zahlung vom {z.datum}")
    for u in buch.umbuchungen:
        for konto in (u.von_konto, u.an_konto):
            if konto != SPENDENTOPF:
                person_pruefen(konto, f"Umbuchung '{u.text}'")


# =============================================================================
# 5. Ergebnisse: Kontostände und Kontrolle
# =============================================================================

def alle_posten(buch: Kassenbuch, bis_monat: str | None = None) -> list[Posten]:
    """Alle Posten bis einschließlich 'bis_monat' (None = alles)."""
    pruefe_eingaben(buch)
    posten = []
    for a in buch.ausgaben:
        posten += posten_aus_ausgabe(a, buch)
    for e in buch.einnahmen:
        posten += posten_aus_einnahme(e, buch)
    for z in buch.zahlungen:
        posten += posten_aus_zahlung(z)
    for s in buch.spenden:
        posten += posten_aus_spende(s)
    for u in buch.umbuchungen:
        posten += posten_aus_umbuchung(u)
    for s in buch.stornos:
        posten += posten_aus_storno(s, buch)
    if bis_monat is not None:
        posten = [p for p in posten if p.monat <= bis_monat]
    return posten


def kontostaende(buch: Kassenbuch, bis_monat: str | None = None) -> dict[str, Fraction]:
    """REGEL 3.2/3.3: Kontostand = Startwert + Summe aller Posten.
    Ergebnis enthält jede Person und den Spendentopf."""
    staende = {p.name: Fraction(p.startsaldo) for p in buch.personen}
    staende[SPENDENTOPF] = Fraction(buch.spendentopf_start)
    for posten in alle_posten(buch, bis_monat):
        staende[posten.konto] += posten.betrag
    return staende


def erwarteter_revolut_stand(buch: Kassenbuch, bis_monat: str | None = None) -> Fraction:
    """So viel muss auf dem Revolut-Konto liegen (Hauptkonto + Spenden-Unterkonto).
    Wird absichtlich NICHT aus den Posten berechnet, sondern direkt aus dem,
    was wirklich über das Konto gelaufen ist. Nur so ist es eine echte Kontrolle."""
    def bis(datum: date) -> bool:
        return bis_monat is None or monat_von(datum) <= bis_monat

    stand = sum((Fraction(p.startsaldo) for p in buch.personen), Fraction(0))
    stand += Fraction(buch.spendentopf_start)
    stand += sum((z.betrag for z in buch.zahlungen if bis(z.datum)), Fraction(0))
    stand += sum((s.betrag for s in buch.spenden if bis(s.datum)), Fraction(0))
    stand += sum((e.betrag for e in buch.einnahmen if bis(e.datum)), Fraction(0))
    # Ein Storno einer Kontobewegung (Zahlung, Spende, Einnahme) nimmt sie wieder heraus.
    for s in buch.stornos:
        if isinstance(s.original, (Zahlung, Spende, Einnahme)) and (bis_monat is None or s.monat <= bis_monat):
            stand -= s.original.betrag
    return stand


def kontrolle(buch: Kassenbuch, bis_monat: str | None = None) -> Fraction:
    """REGEL 3.5: Summe aller Kontostände (inkl. Spendentopf) = erwarteter Revolut-Stand.
    Gibt den Revolut-Stand zurück oder meldet einen Fehler."""
    summe_konten = sum(kontostaende(buch, bis_monat).values(), Fraction(0))
    revolut = erwarteter_revolut_stand(buch, bis_monat)
    if summe_konten != revolut:
        raise Fehler(f"Kontrolle fehlgeschlagen: Summe der Konten {anzeigen(summe_konten)}, "
                     f"Revolut müsste {anzeigen(revolut)} sein.")
    return revolut
