"""
auto.py – Die Autoabrechnung.

Aus Fahrtenbuch und Kosten eines Fahrzeugs werden ganz normale Ausgaben mit Teilen,
die dann logik.py verteilt. Neue Grundregeln gibt es hier keine, nur die Umrechnung
"gefahrene km  ->  Teile".

ABLAUF EINER ABRECHNUNG (z. B. ein Quartal)
  1. km einer Fahrt = km-Stand am Ende − km-Stand am Ende der vorigen Fahrt
  2. Die km einer Fahrt werden gleichmäßig auf ihre Mitfahrer verteilt.
     Ein Mitfahrer ist eine Person ODER eine Kategorie (z. B. "Hausprojekt", "Hühner").
  3. Jede Kostenposition wird "nach Nutzung" verteilt:
        - Personen im Verhältnis ihrer km
        - die km einer Kategorie nach dem Schlüssel dieser Kategorie
     Wer bezahlt hat, bekommt den Betrag gutgeschrieben (wie bei jeder Ausgabe).
  4. Fixkosten (Steuer, Versicherung): nur der Teil, der in den Zeitraum fällt, z. B. 3/12.
  5. Verschleißpauschale (nur wenn das Fahrzeug eine hat): Der Halter bekommt
     gefahrene km × Pauschale, verteilt nach Nutzung.
  6. Sonstige Kosten (Reifen, Reparatur …): wie Tanken nach Nutzung im Abrechnungszeitraum.

Wer ausgezogen ist, aber noch ein offenes Konto hat, wird ganz normal mit seinen km belastet
(und gleicht das danach aus). Wer schon ENDABGERECHNET ist, wird nicht mehr belastet:
seine km fallen heraus, die Kosten verteilen sich auf die übrigen Nutzer im Verhältnis ihrer km.
"""

from dataclasses import dataclass
from datetime import date
from fractions import Fraction

from wg_kasse.logik import Ausgabe, Fehler, NachGewichten, NachSchluessel, Person, Teil
from wg_kasse.anzeige import anzeigen
from wg_kasse.monate import monat_von


# =============================================================================
# 1. Die Daten
# =============================================================================

@dataclass
class Fahrzeug:
    name: str
    kategorie: str                          # unter dieser Kategorie erscheinen die Kosten
    km_start: int                           # km-Stand vor der ersten Fahrt im Fahrtenbuch
    halter: str | None = None               # Person, der das Auto gehört; Gemeinschaftsauto: None
    verschleiss_pro_km: Fraction | None = None   # z. B. 0,05 €; beim Micra: None


@dataclass
class Fahrt:
    datum: date
    km_ende: int                            # km-Stand am Ende der Fahrt
    mitfahrer: list[str]                    # Personen und/oder Kategorien ("für wen")
    km_anfang: int | None = None            # nur zur Kontrolle beim Eintragen: muss das Ende der vorigen
                                            # Fahrt sein (nicht gespeichert – ergibt sich immer daraus)


@dataclass
class Tankung:
    datum: date
    betrag: Fraction
    bezahlt_von: str
    kommentar: str = ""


@dataclass
class Fixkosten:
    """Im Voraus bezahlt, z. B. Versicherung für 2027: gueltig_von='2027-01', gueltig_bis='2027-12'."""
    bezeichnung: str
    betrag: Fraction
    bezahlt_von: str
    gueltig_von: str
    gueltig_bis: str


@dataclass
class SonstigeKosten:
    """Reifen, Reparatur, TÜV … – verteilt wie Tanken: nach gefahrenen km im Abrechnungszeitraum."""
    datum: date
    betrag: Fraction
    bezahlt_von: str
    bezeichnung: str


@dataclass
class Autoabrechnung:
    """Das Ergebnis: die Ausgaben zum Buchen, dazu Zahlen für den Bericht."""
    von: str
    bis: str
    km: dict[str, Fraction]                 # km je Person/Kategorie im Zeitraum
    gesamt_km: Fraction
    kostenpool: Fraction                    # Tanken + Fixkosten-Anteile
    preis_pro_km: Fraction
    verschleiss: Fraction
    ausgaben: list[Ausgabe]


# =============================================================================
# 2. Monate und Zeiträume
# =============================================================================

def anzahl_monate(von: str, bis: str) -> int:
    """'2027-01' bis '2027-03' -> 3 (beide Monate zählen mit)."""
    anzahl = (int(bis[:4]) - int(von[:4])) * 12 + int(bis[5:]) - int(von[5:]) + 1
    if anzahl < 1:
        raise Fehler(f"Der Zeitraum {von} bis {bis} ist leer.")
    return anzahl


def gemeinsame_monate(a_von: str, a_bis: str, b_von: str, b_bis: str) -> int:
    """Wie viele Monate zwei Zeiträume gemeinsam haben. Beispiel:
    Versicherung 2027-01…2027-12 und Quartal 2027-04…2027-06 -> 3."""
    von, bis = max(a_von, b_von), min(a_bis, b_bis)
    return 0 if von > bis else anzahl_monate(von, bis)


def im_zeitraum(monat: str, von: str | None, bis: str | None) -> bool:
    return (von is None or von <= monat) and (bis is None or monat <= bis)


def offener_rest(fk: Fixkosten, bis_monat: str) -> Fraction:
    """Wie viel einer Fixkosten-Zahlung nach 'bis_monat' noch nicht verrechnet ist."""
    gesamt = anzahl_monate(fk.gueltig_von, fk.gueltig_bis)
    verbraucht = gemeinsame_monate(fk.gueltig_von, fk.gueltig_bis, fk.gueltig_von, bis_monat)
    return fk.betrag * (gesamt - verbraucht) / gesamt


# =============================================================================
# 3. Kilometer
# =============================================================================

def km_je_fahrt(fz: Fahrzeug, fahrten: list[Fahrt]) -> list[tuple[Fahrt, int]]:
    """Schritt 1: km jeder Fahrt aus den km-Ständen. Prüft, dass alles lückenlos aufsteigt."""
    ergebnis = []
    vorher_km, vorher_datum = fz.km_start, None
    for f in sorted(fahrten, key=lambda f: f.km_ende):
        if f.km_ende <= vorher_km:
            raise Fehler(f"Fahrt vom {f.datum:%d.%m.%Y}: km-Stand {f.km_ende} ist nicht größer "
                         f"als der vorherige ({vorher_km}).")
        if vorher_datum is not None and f.datum < vorher_datum:
            raise Fehler(f"Fahrt vom {f.datum:%d.%m.%Y} hat einen höheren km-Stand als die Fahrt "
                         f"vom {vorher_datum:%d.%m.%Y}, liegt aber davor.")
        if not f.mitfahrer:
            raise Fehler(f"Fahrt vom {f.datum:%d.%m.%Y} hat keine Mitfahrer.")
        ergebnis.append((f, f.km_ende - vorher_km))
        vorher_km, vorher_datum = f.km_ende, f.datum
    return ergebnis


def km_pro_nutzer(fz: Fahrzeug, fahrten: list[Fahrt], von: str | None, bis: str | None) -> dict[str, Fraction]:
    """Schritt 2: km je Person/Kategorie im Zeitraum (Fahrt-km gleichmäßig auf die Mitfahrer)."""
    km: dict[str, Fraction] = {}
    for fahrt, gefahren in km_je_fahrt(fz, fahrten):
        if im_zeitraum(monat_von(fahrt.datum), von, bis):
            for name in fahrt.mitfahrer:
                km[name] = km.get(name, Fraction(0)) + Fraction(gefahren, len(fahrt.mitfahrer))
    return km


def pruefe_mitfahrer(fahrten: list[Fahrt], personen: list[Person], kategorien: list[str]):
    namen = {p.name for p in personen}
    for f in fahrten:
        for name in f.mitfahrer:
            if name in namen and name in kategorien:
                raise Fehler(f"'{name}' ist sowohl Person als auch Kategorie – bitte eindeutig benennen.")
            if name not in namen and name not in kategorien:
                raise Fehler(f"Fahrt vom {f.datum:%d.%m.%Y}: '{name}' ist weder Person noch Kategorie.")


def nutzungs_teile(betrag: Fraction, km: dict[str, Fraction], belastbare: set[str],
                   kategorien: list[str]) -> list[Teil]:
    """Schritt 3: macht aus 'nach Nutzung' konkrete Teile für logik.py.
        - je Kategorie ein Teil 'nach Schlüssel' mit km der Kategorie / alle km
        - ein Teil 'nach Gewichten' für alle Personen, Gewicht = ihre km
    Endabgerechnete Personen (nicht in 'belastbare') fallen heraus."""
    personen_km = {n: k for n, k in km.items() if n in belastbare and k > 0}
    kategorien_km = {n: k for n, k in km.items() if n in kategorien and k > 0}
    gesamt = sum(personen_km.values(), Fraction(0)) + sum(kategorien_km.values(), Fraction(0))
    if gesamt == 0:
        raise Fehler("Im Bezugszeitraum gibt es keine Fahrten (von Personen mit offenem Konto) – "
                     "die Kosten können nicht nach Nutzung verteilt werden.")
    teile = [Teil(NachSchluessel(kat), betrag=betrag * k / gesamt) for kat, k in kategorien_km.items()]
    if personen_km:
        rest = betrag - sum((t.betrag for t in teile), Fraction(0))   # exakt der Personen-Anteil
        teile.append(Teil(NachGewichten(personen_km), betrag=rest))
    return teile


# =============================================================================
# 4. Die Abrechnung
# =============================================================================

def abrechnen(fz: Fahrzeug, fahrten: list[Fahrt], tankungen: list[Tankung], fixkosten: list[Fixkosten],
              sonstige: list[SonstigeKosten], personen: list[Person], kategorien: list[str],
              von: str, bis: str) -> Autoabrechnung:
    """Rechnet den Zeitraum von..bis ab. Gebucht wird im Monat 'bis'."""
    pruefe_mitfahrer(fahrten, personen, kategorien)
    for f in fahrten:
        if fz.kategorie in f.mitfahrer:
            raise Fehler(f"Fahrt mit km-Stand {f.km_ende}: '{fz.kategorie}' ist die Kategorie des Fahrzeugs selbst "
                         f"und kann kein Mitfahrer sein. Bitte die Fahrt löschen und neu eintragen.")
    belastbare = {p.name for p in personen if p.endabgerechnet is None}   # Konto noch offen
    km = km_pro_nutzer(fz, fahrten, von, bis)
    ausgaben: list[Ausgabe] = []

    def buchen(betrag: Fraction, bezahlt_von: str, teile: list[Teil], text: str):
        ausgaben.append(Ausgabe(bis, betrag, bezahlt_von, fz.kategorie, teile, f"{fz.name}: {text}"))

    # Tanken im Zeitraum
    kostenpool = Fraction(0)
    for t in tankungen:
        if im_zeitraum(monat_von(t.datum), von, bis):
            buchen(t.betrag, t.bezahlt_von, nutzungs_teile(t.betrag, km, belastbare, kategorien),
                   f"Tanken {t.datum:%d.%m.%Y}")
            kostenpool += t.betrag

    # Fixkosten: nur der Anteil dieses Zeitraums
    for fk in fixkosten:
        monate = gemeinsame_monate(fk.gueltig_von, fk.gueltig_bis, von, bis)
        if monate:
            gesamt_monate = anzahl_monate(fk.gueltig_von, fk.gueltig_bis)
            anteil = fk.betrag * monate / gesamt_monate
            buchen(anteil, fk.bezahlt_von, nutzungs_teile(anteil, km, belastbare, kategorien),
                   f"{fk.bezeichnung} ({monate} von {gesamt_monate} Monaten)")
            kostenpool += anteil

    # Verschleißpauschale an den Halter
    gesamt_km = sum(km.values(), Fraction(0))
    verschleiss = Fraction(0)
    if fz.verschleiss_pro_km and gesamt_km:
        if not fz.halter:
            raise Fehler(f"{fz.name} hat eine Verschleißpauschale, aber keinen Halter.")
        verschleiss = gesamt_km * fz.verschleiss_pro_km
        buchen(verschleiss, fz.halter, nutzungs_teile(verschleiss, km, belastbare, kategorien),
               f"Verschleiß {gesamt_km} km × {anzeigen(fz.verschleiss_pro_km)}")

    # Sonstige Kosten im Zeitraum: wie Tanken nach gefahrenen km
    for s in sonstige:
        if im_zeitraum(monat_von(s.datum), von, bis):
            buchen(s.betrag, s.bezahlt_von, nutzungs_teile(s.betrag, km, belastbare, kategorien), s.bezeichnung)

    return Autoabrechnung(von, bis, km, gesamt_km, kostenpool,
                          kostenpool / gesamt_km if gesamt_km else Fraction(0), verschleiss, ausgaben)
