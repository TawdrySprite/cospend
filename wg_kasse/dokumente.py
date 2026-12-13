"""
Bilder (PNG) und PDFs – ohne Browser, nur mit Python-Bibliotheken (Pillow, fpdf2) und der
mitgelieferten Schrift im Ordner schrift/. Läuft damit auf jedem Rechner, auf dem das Programm läuft.

  kontostaende_bild()   – das Bild für die Gruppe: Kontostände am Monatsende
  anteile_bild()        – das Bild für die Gruppe: Anteile je Person und Kategorie, mit Prozent
  monatsbericht_pdf()   – der ausführliche Monatsbericht (für Rückfragen, Plenum)
  autoabrechnung_pdf()  – Autoabrechnung eines oder aller Fahrzeuge

Gerechnet wird nicht hier, sondern in bericht.py / logik.py – hier wird nur dargestellt.
"""

from dataclasses import dataclass
from datetime import date
from fractions import Fraction
from io import BytesIO
from pathlib import Path

from fpdf import FPDF
from fpdf.enums import MethodReturnValue
from PIL import Image, ImageDraw, ImageFont

from wg_kasse import bericht
from wg_kasse.logik import DIREKT_VOM_KONTO, SPENDENTOPF, Kassenbuch, anzeigen, erwarteter_revolut_stand, kontostaende, monat_von

SCHRIFT = Path(__file__).parent / "schrift"
GRUEN, ROT, GRAU, DUNKEL = (26, 127, 55), (198, 40, 40), (107, 118, 132), (31, 41, 55)
HELL, KOPF, GELB = (244, 246, 249), (232, 236, 241), (255, 243, 205)


def euro_pm(b: Fraction) -> str:
    """Veränderung mit Vorzeichen: '+12,00 €' / '-12,00 €'."""
    return ("+" if b > 0 else "") + anzeigen(b)


def farbe_von(b: Fraction):
    return GRUEN if b > 0 else ROT if b < 0 else GRAU


# =============================================================================
# Bilder für die Gruppe (Pillow)
# =============================================================================

S = 2                                          # doppelte Auflösung, damit es auf dem Handy scharf ist


def _schrift(groesse: int, fett: bool = False):
    return ImageFont.truetype(str(SCHRIFT / ("DejaVuSans-Bold.ttf" if fett else "DejaVuSans.ttf")), groesse * S)


def _breite(text: str, schrift) -> int:
    return int(schrift.getlength(text))


def _png(bild: Image.Image) -> bytes:
    puffer = BytesIO()
    bild.save(puffer, format="PNG", optimize=True)
    return puffer.getvalue()


def kontostaende_bild(buch: Kassenbuch, monat: str, vorlaeufig: bool) -> bytes:
    """Kontostand jeder Person am Ende von 'monat' – zum Posten in der Gruppe."""
    zeilen = bericht.teilen_kontostaende(buch, monat)
    titel, normal, klein = _schrift(26, True), _schrift(18), _schrift(14)
    zahl = _schrift(18, True)
    rand, zeile_h = 28 * S, 38 * S
    name_b = max(_breite(n, normal) for n, _ in zeilen)
    zahl_b = max(_breite(anzeigen(b), zahl) for _, b in zeilen)
    untertitel = f"Ende {bericht.monat_lang(monat)}" + (" – vorläufig" if vorlaeufig else "")
    hinweis = "Plus = Guthaben · Minus = Schulden"
    breite = max(name_b + zahl_b + 60 * S, _breite("Kontostände", titel), _breite(untertitel, normal),
                 _breite(hinweis, klein)) + 2 * rand
    kopf_h = 96 * S
    hoehe = kopf_h + zeile_h * len(zeilen) + 12 * S + 56 * S
    bild = Image.new("RGB", (breite, hoehe), "white")
    d = ImageDraw.Draw(bild)
    d.text((rand, 22 * S), "Kontostände", font=titel, fill=DUNKEL)
    d.text((rand, 60 * S), untertitel, font=normal, fill=GRAU)
    y = kopf_h
    for i, (name, b) in enumerate(zeilen):
        if name == SPENDENTOPF:                                    # Spendentopf abgesetzt
            y += 12 * S
            d.line((rand, y - 6 * S, breite - rand, y - 6 * S), fill=KOPF, width=S)
        elif i % 2 == 0:
            d.rectangle((rand - 10 * S, y, breite - rand + 10 * S, y + zeile_h), fill=HELL)
        mitte = y + zeile_h // 2
        d.text((rand, mitte), name, font=normal, fill=GRAU if name == SPENDENTOPF else DUNKEL, anchor="lm")
        d.text((breite - rand, mitte), anzeigen(b), font=zahl, fill=farbe_von(b), anchor="rm")
        y += zeile_h
    d.text((rand, y + 20 * S), hinweis, font=klein, fill=GRAU)
    return _png(bild)


def _umbrechen(text: str, schrift, max_b: int) -> list[str]:
    """Kategorienamen im Tabellenkopf auf höchstens zwei Zeilen verteilen."""
    woerter, zeilen = text.split(), [""]
    for w in woerter:
        probe = (zeilen[-1] + " " + w).strip()
        if _breite(probe, schrift) <= max_b or not zeilen[-1]:
            zeilen[-1] = probe
        else:
            zeilen.append(w)
    return zeilen[:2]


def anteile_bild(buch: Kassenbuch, monat: str, kategorien: list[str], alle_monate: list[str] | None = None) -> bytes:
    """Anteile jeder Person je Kategorie, darunter der Prozentanteil an den Kosten der Kategorie.
    Mit alle_monate kommen unten zwei Zeilen dazu (Motivation, 100 einzutragen):
      Ø Anteil      = Summe der Anteile ÷ alle, die im Monat hier wohnen
      wenn alle 100 = Kosten pro Kopf und Monat, wenn alle 100 hätten – statt tatsächlich für jemand mit 100;
                      Durchschnitt über den LÄNGSTEN Zeitraum (alle abgeschlossenen Monate), damit eine einzelne
                      Großbestellung den Wert nicht verfälscht."""
    personen, tabelle = bericht.anteile_uebersicht(buch, monat, kategorien)
    solidaritaet, zeitraum = {}, []
    if alle_monate:
        zeitraum = bericht.abgeschlossene_monate(alle_monate, monat)
        solidaritaet = bericht.wenn_alle_100(buch, zeitraum)
    bewohner = sum(1 for p in buch.personen if p.wohnt_im(monat))
    titel, normal, fett, klein = _schrift(26, True), _schrift(17), _schrift(15, True), _schrift(13)
    rand, zeile_h, kopf_zeile = 28 * S, 50 * S, 20 * S
    extra = ["Ø Anteil", "wenn alle 100"] if solidaritaet else []
    name_b = max([_breite(n, normal) for n in personen + ["Summe"]] + [_breite(n, fett) for n in extra],
                 default=80 * S) + 24 * S
    spalten_b = []
    for k in kategorien:
        inhalt_b = _breite("100,0 %", klein) + 22 * S
        if k in solidaritaet:
            inhalt_b = max(inhalt_b, _breite(f"statt {anzeigen(solidaritaet[k]['tatsaechlich'])}", klein) + 22 * S,
                           _breite(anzeigen(solidaritaet[k]["wenn_alle"]), fett) + 22 * S)
        spalten_b.append(max(inhalt_b, max(_breite(z, fett) for z in _umbrechen(k, fett, 130 * S)) + 22 * S))
    untertitel = f"gültig im {bericht.monat_lang(monat)}"
    hinweis = ["Oben: Anteil (0–100). Darunter: Anteil an den Kosten der Kategorie",
               "= eigener Anteil ÷ Summe aller Anteile der Kategorie."]
    if solidaritaet:
        hinweis += ["",
                    f"Ø Anteil = Summe der Anteile ÷ alle {bewohner}, die hier wohnen (ohne Eintrag = 0).",
                    "Wenn alle 100: Kosten pro Kopf und Monat, wenn alle 100 eintragen würden –",
                    "statt dem, was jemand mit 100 tatsächlich zahlt. Je mehr 100 eintragen,",
                    "desto weniger zahlen alle mit 100.",
                    f"Durchschnitt {bericht.zeitraum_text(zeitraum)}."]
    tabelle_b = name_b + sum(spalten_b)
    breite = max([tabelle_b, _breite("Anteile", titel)] + [_breite(h, klein) for h in hinweis]) + 2 * rand
    kopf_zeilen = max((len(_umbrechen(k, fett, 130 * S)) for k in kategorien), default=1)
    kopf_h = 96 * S + kopf_zeilen * kopf_zeile + 16 * S
    hoehe = kopf_h + zeile_h * (len(personen) + 1 + len(extra)) + 30 * S + len(hinweis) * 20 * S + 20 * S
    bild = Image.new("RGB", (breite, hoehe), "white")
    d = ImageDraw.Draw(bild)
    d.text((rand, 22 * S), "Anteile", font=titel, fill=DUNKEL)
    d.text((rand, 60 * S), untertitel, font=normal, fill=GRAU)
    # Kopf: Kategorien
    y0 = 96 * S
    d.rectangle((rand - 10 * S, y0 - 6 * S, rand + tabelle_b, kopf_h - 4 * S), fill=KOPF)
    x = rand + name_b
    for k, b in zip(kategorien, spalten_b):
        for j, z in enumerate(_umbrechen(k, fett, 130 * S)):
            d.text((x + b // 2, y0 + j * kopf_zeile), z, font=fett, fill=DUNKEL, anchor="ma")
        x += b
    # Zeilen: Personen
    y = kopf_h
    for i, n in enumerate(personen):
        if i % 2 == 1:
            d.rectangle((rand - 10 * S, y, rand + tabelle_b, y + zeile_h), fill=HELL)
        d.text((rand, y + zeile_h // 2), n, font=normal, fill=DUNKEL, anchor="lm")
        x = rand + name_b
        for k, b in zip(kategorien, spalten_b):
            anteil, prozent = tabelle[k][n]
            if anteil:
                d.text((x + b // 2, y + 6 * S), bericht.zahl_kurz(anteil), font=normal, fill=DUNKEL, anchor="ma")
                d.text((x + b // 2, y + 28 * S), bericht.prozent_text(prozent), font=klein, fill=GRAU, anchor="ma")
            else:
                d.text((x + b // 2, y + zeile_h // 2), "–", font=normal, fill=GRAU, anchor="mm")
            x += b
        y += zeile_h
    # Summe
    d.line((rand - 10 * S, y, rand + tabelle_b, y), fill=GRAU, width=S)
    d.text((rand, y + zeile_h // 2), "Summe", font=fett, fill=DUNKEL, anchor="lm")
    x = rand + name_b
    for k, b in zip(kategorien, spalten_b):
        werte = [a for a, _ in tabelle[k].values() if a]
        d.text((x + b // 2, y + 6 * S), bericht.zahl_kurz(sum(werte, Fraction(0))), font=fett, fill=DUNKEL, anchor="ma")
        d.text((x + b // 2, y + 28 * S), f"{len(werte)} Pers.", font=klein, fill=GRAU, anchor="ma")
        x += b
    # Ø Anteil und „wenn alle 100“
    if solidaritaet:
        y += zeile_h
        d.rectangle((rand - 10 * S, y, rand + tabelle_b, y + 2 * zeile_h), fill=GELB)
        d.text((rand, y + zeile_h // 2), "Ø Anteil", font=fett, fill=DUNKEL, anchor="lm")
        d.text((rand, y + zeile_h + zeile_h // 2), "wenn alle 100", font=fett, fill=DUNKEL, anchor="lm")
        x = rand + name_b
        for k, b in zip(kategorien, spalten_b):
            summe = sum((a for a, _ in tabelle[k].values()), Fraction(0))
            if bewohner:
                d.text((x + b // 2, y + 6 * S), bericht.anteil_text(summe / bewohner), font=fett, fill=DUNKEL, anchor="ma")
                d.text((x + b // 2, y + 28 * S), "von 100", font=klein, fill=GRAU, anchor="ma")
            if k in solidaritaet:
                s = solidaritaet[k]
                d.text((x + b // 2, y + zeile_h + 6 * S), anzeigen(s["wenn_alle"]), font=fett, fill=GRUEN, anchor="ma")
                d.text((x + b // 2, y + zeile_h + 28 * S),
                       f"statt {anzeigen(s['tatsaechlich'])}" if s["mehr"] else "alle haben 100", font=klein,
                       fill=GRAU, anchor="ma")
            x += b
        y += zeile_h
    y += zeile_h + 14 * S
    for j, z in enumerate(hinweis):
        d.text((rand, y + j * 20 * S), z, font=klein, fill=GRAU)
    return _png(bild)


# =============================================================================
# PDFs (fpdf2)
# =============================================================================

@dataclass
class Z:
    """Eine Tabellenzelle mit Formatierung."""
    text: str
    farbe: tuple = DUNKEL
    fett: bool = False


def betrag_zelle(b: Fraction, fett: bool = False) -> Z:
    return Z(anzeigen(b), farbe_von(b), fett)


def veraenderung_zelle(b: Fraction, fett: bool = False, leer: bool = False) -> Z:
    return Z("" if leer and not b else euro_pm(b), farbe_von(b), fett)


class _PDF(FPDF):
    def __init__(self, kopfzeile: str):
        super().__init__(format="A4")
        self.kopfzeile = kopfzeile
        self.add_font("DejaVu", "", str(SCHRIFT / "DejaVuSans.ttf"))
        self.add_font("DejaVu", "B", str(SCHRIFT / "DejaVuSans-Bold.ttf"))
        self.set_auto_page_break(True, 16)
        self.set_margins(14, 14, 14)

    def header(self):
        self.set_font("DejaVu", "", 8)
        self.set_text_color(*GRAU)
        self.cell(0, 5, self.kopfzeile, new_x="LMARGIN", new_y="NEXT")
        self.ln(2)

    def footer(self):
        self.set_y(-12)
        self.set_font("DejaVu", "", 8)
        self.set_text_color(*GRAU)
        self.cell(0, 5, f"erstellt {date.today():%d.%m.%Y} · Seite {self.page_no()}/{{nb}}", align="R")

    def seite(self, quer: bool = False):
        self.add_page(orientation="L" if quer else "P")

    def ueberschrift(self, text: str, groesse: int = 15):
        if self.will_page_break(18):
            self.add_page(orientation=self.cur_orientation)
        self.set_font("DejaVu", "B", groesse)
        self.set_text_color(*DUNKEL)
        self.cell(0, groesse * 0.6, text, new_x="LMARGIN", new_y="NEXT")
        self.ln(2)

    def absatz(self, text: str, groesse: int = 9, farbe=GRAU):
        self.set_font("DejaVu", "", groesse)
        self.set_text_color(*farbe)
        self.multi_cell(0, groesse * 0.5, text, new_x="LMARGIN", new_y="NEXT")
        self.ln(1)

    def _passend(self, text: str, breite: float) -> str:
        if self.get_string_width(text) <= breite - 2:
            return text
        while text and self.get_string_width(text + "…") > breite - 2:
            text = text[:-1]
        return text + "…"

    def tabelle(self, kopf: list[str], zeilen: list[list], breiten: list[float], rechts: set[int] = frozenset(),
                groesse: int = 9, hervorheben: set[int] = frozenset(), umbrechen: set[int] = frozenset()):
        """Einfache Tabelle mit Kopf (wird nach Seitenumbruch wiederholt), abwechselnd hinterlegt.
        Zellen: Text oder Z(text, farbe, fett). hervorheben: Zeilennummern mit gelbem Hintergrund.
        umbrechen: Spalten, deren Text auf mehrere Zeilen umbrochen wird (statt mit „…“ gekürzt)."""
        h = groesse * 0.62

        def kopfzeile():
            self.set_font("DejaVu", "B", groesse)
            self.set_fill_color(*KOPF)
            self.set_text_color(*DUNKEL)
            for i, (t, b) in enumerate(zip(kopf, breiten)):
                self.cell(b, h, self._passend(t, b), border=0, fill=True, align="R" if i in rechts else "L")
            self.ln(h)
        kopfzeile()
        for nr, zeile in enumerate(zeilen):
            zellen = [zelle if isinstance(zelle, Z) else Z(str(zelle)) for zelle in zeile]
            anzahl = 1                                      # Zeilenhöhe: so viele Textzeilen wie die längste Zelle
            for i in umbrechen:
                self.set_font("DejaVu", "B" if zellen[i].fett else "", groesse)
                anzahl = max(anzahl, len(self.multi_cell(breiten[i], h, zellen[i].text, dry_run=True,
                                                         output=MethodReturnValue.LINES)))
            zeile_h = h * anzahl
            if self.will_page_break(zeile_h):
                self.add_page(orientation=self.cur_orientation)
                kopfzeile()
            x0, y0 = self.get_x(), self.get_y()
            if nr in hervorheben or nr % 2 == 1:
                self.set_fill_color(*(GELB if nr in hervorheben else HELL))
                self.rect(x0, y0, sum(breiten[:len(zellen)]), zeile_h, style="F")
            for i, (z, b) in enumerate(zip(zellen, breiten)):
                self.set_font("DejaVu", "B" if z.fett else "", groesse)
                self.set_text_color(*z.farbe)
                if i in umbrechen:
                    self.multi_cell(b, h, z.text, align="R" if i in rechts else "L", new_x="RIGHT", new_y="TOP")
                else:
                    self.cell(b, h, self._passend(z.text, b), align="R" if i in rechts else "L")
            self.set_xy(x0, y0 + zeile_h)
        self.ln(3)


def _fertig(pdf: _PDF) -> bytes:
    return bytes(pdf.output())


def monatsbericht_pdf(buch: Kassenbuch, monat: str, offen: bool, alle_monate: list[str],
                      details: bool = True, kontoauszuege: bool = True, statistik: bool = True,
                      vollstaendig: bool = False, autos: dict | None = None) -> bytes:
    """Der Monatsbericht zum Lesen und Drucken.
    vollstaendig=False: Kontoauszüge zusammengefasst (für Rückfragen, Plenum).
    vollstaendig=True:  jede einzelne Buchung, jede Person auf eigener Seite (Expertendatei).
    autos: die im Monat gebuchten Autoabrechnungen (siehe bericht.kontoauszug_kurz)."""
    name = bericht.monat_lang(monat)
    pdf = _PDF(f"CoSpend – Monatsbericht {name}" + (" – vollständig" if vollstaendig else "")
               + (" (vorläufig – Monat noch offen)" if offen else ""))
    vorher, nachher = kontostaende(buch, bericht.vormonat(monat)), kontostaende(buch, monat)
    det = bericht.details(buch, monat)
    personen = [p.name for p in buch.personen
                if vorher[p.name] or nachher[p.name] or det[p.name]["summe"] or p.wohnt_im(monat)]

    # --- Kontostände ---
    pdf.seite()
    pdf.ueberschrift(f"Monatsbericht {name}" + (" (vollständig)" if vollstaendig else "")
                     + (" – vorläufig" if offen else ""), 18)
    pdf.ueberschrift("Kontostände", 13)
    zeilen = [[n, betrag_zelle(vorher[n]), veraenderung_zelle(nachher[n] - vorher[n]), betrag_zelle(nachher[n], True)]
              for n in personen + [SPENDENTOPF]]
    pdf.tabelle(["Person", "Ende Vormonat", "Veränderung", f"Stand Ende {monat}"], zeilen, [70, 38, 38, 40], {1, 2, 3})
    pdf.absatz(f"Auf dem Revolut-Konto (Hauptkonto + Spenden-Unterkonto) müssen Ende {name} "
               f"{anzeigen(erwarteter_revolut_stand(buch, monat))} liegen, davon im Spenden-Unterkonto "
               f"{anzeigen(nachher[SPENDENTOPF])}.", 10, DUNKEL)
    pdf.absatz("Plus = Guthaben, Minus = Schulden. Beträge auf Cent gerundet; das Programm rechnet exakt, "
               "die Summe der gerundeten Werte kann daher um wenige Cent abweichen.")

    # --- Einträge des Monats ---
    pdf.ueberschrift("Einträge des Monats", 13)
    storniert = [s.original for s in buch.stornos]
    ausgaben = [a for a in buch.ausgaben if a.monat == monat]
    if ausgaben:
        pdf.ueberschrift(f"Ausgaben ({len(ausgaben)}) – Summe {anzeigen(sum((a.betrag for a in ausgaben), Fraction(0)))}", 11)
        pdf.tabelle(["bezahlt von", "Kategorie", "Betrag", "verteilt", "Kommentar"],
                    [[a.ausgelegt_von, "" if a.kategorie == bericht.OHNE_KATEGORIE else a.kategorie, anzeigen(a.betrag),
                      bericht.teile_kurz(a.teile) or f"Schlüssel {a.kategorie}",
                      (a.datum.strftime("%d.%m.%Y ") if a.datum else "") + a.kommentar +
                      (" (storniert)" if any(a is o for o in storniert) else "")] for a in ausgaben],
                    [30, 30, 24, 50, 48], {2}, 8)
    for titel, eintraege, spalten in (
            ("Zahlungen", [e for e in buch.zahlungen if monat_von(e.datum) == monat],
             lambda e: [e.datum.strftime("%d.%m.%Y"), e.person, e.betrag, e.notiz]),
            ("Spendeneinnahmen", [e for e in buch.spenden if monat_von(e.datum) == monat and e.betrag > 0],
             lambda e: [e.datum.strftime("%d.%m.%Y"), e.spender or "(anonym)", e.betrag, e.zweck]),
            ("Ausgaben direkt vom Spendenkonto", [e for e in buch.spenden if monat_von(e.datum) == monat and e.betrag < 0],
             lambda e: [e.datum.strftime("%d.%m.%Y"), DIREKT_VOM_KONTO, -e.betrag,
                        f"{e.zweck} ({e.kategorie})" if e.kategorie else e.zweck]),
            ("Einnahmen", [e for e in buch.einnahmen if monat_von(e.datum) == monat],
             lambda e: [e.datum.strftime("%d.%m.%Y"), e.von, e.betrag, f"{e.kategorie} {e.kommentar}".strip()])):
        if not eintraege:
            continue
        pdf.ueberschrift(f"{titel} ({len(eintraege)})", 11)
        pdf.tabelle(["Datum", "Wer", "Betrag", "Text"],
                    [[d, w, anzeigen(b), t] for d, w, b, t in map(spalten, eintraege)], [24, 46, 26, 86], {2}, 8)
    if not ausgaben and not any(monat_von(e.datum) == monat for e in buch.zahlungen + buch.spenden + buch.einnahmen):
        pdf.absatz("Keine Einträge in diesem Monat.")

    # --- Details (quer, weil viele Spalten) ---
    if details:
        pdf.seite(quer=True)
        pdf.ueberschrift("Details: Woraus setzt sich die Veränderung zusammen?", 13)
        kategorien = sorted({k for n in personen for k in det[n]["kategorien"]})
        kopf = ["Person", "ausgelegt"] + kategorien + ["Zahlungen", "Sonstiges", "Veränderung"]
        zahl_b = min(26, (269 - 34) / (len(kopf) - 1))
        zeilen = [[n] + [veraenderung_zelle(w, leer=True) for w in
                         [det[n]["ausgelegt"]] + [det[n]["kategorien"].get(k, Fraction(0)) for k in kategorien] +
                         [det[n]["zahlungen"], det[n]["sonstiges"]]] + [veraenderung_zelle(det[n]["summe"], True)]
                  for n in personen]
        pdf.tabelle(kopf, zeilen, [34] + [zahl_b] * (len(kopf) - 1), set(range(1, len(kopf))),
                    8 if len(kopf) <= 10 else 7)
        pdf.absatz("Kategorien: Minus = eigener Kostenanteil, Plus = Gutschrift aus Einnahmen. "
                   "Sonstiges = Stornos, Umbuchungen.")

    # --- Statistik ---
    if statistik:
        pdf.seite()
        pdf.ueberschrift("Statistik: Ausgaben je Kategorie", 13)
        bis_hier = [m for m in alle_monate if m <= monat]
        je_kat = bericht.ausgaben_je_kategorie(buch, bis_hier)
        gesamt: dict[str, Fraction] = {}
        for werte in je_kat.values():
            for m, w in werte.items():
                gesamt[m] = gesamt.get(m, Fraction(0)) + w
        zeilen, gelb = [], set()
        for nr, (k, werte) in enumerate(list(je_kat.items()) + [("Gesamt", gesamt)]):
            jetzt, vor = werte.get(monat, Fraction(0)), werte.get(bericht.vormonat(monat), Fraction(0))
            schnitt = bericht.durchschnitt([werte.get(m, Fraction(0)) for m in bis_hier if m < monat][-6:])
            if schnitt > 0 and jetzt > schnitt * Fraction(5, 4):
                gelb.add(nr)
            aenderung = f"{float((jetzt - vor) / vor * 100):+.0f} %".replace("-", "−") if vor else ""
            zeilen.append([Z(k, fett=k == "Gesamt"), Z(anzeigen(jetzt), fett=True), anzeigen(vor), anzeigen(schnitt), aenderung])
        pdf.tabelle(["Kategorie", monat, bericht.vormonat(monat), "Ø 6 Monate davor", "zum Vormonat"],
                    zeilen, [50, 30, 32, 38, 32], {1, 2, 3, 4}, hervorheben=gelb)
        pdf.absatz("Gelb = mehr als 25 % über dem Durchschnitt der 6 Monate davor. Stornierte Ausgaben zählen nicht mit.")
        pro_anteil = bericht.kosten_pro_anteil(buch, bis_hier)
        if pro_anteil:
            pdf.ueberschrift("Statistik: Kosten pro voller Anteil", 13)
            zeilen, gelb = [], set()
            for nr, (k, zeile) in enumerate(pro_anteil.items()):
                v = bericht.vergleich(zeile["werte"], bis_hier, monat)
                if v["auffaellig"]:
                    gelb.add(nr)
                text = lambda w: "–" if w is None else anzeigen(w)
                aenderung = f"{float(v['aenderung']):+.0f} %".replace("-", "−") if v["aenderung"] is not None else ""
                koepfe = bericht.zahl_kurz(zeile["koepfe"][monat]) if monat in zeile["koepfe"] else ""
                zeilen.append([Z(k, fett=k == "Gesamt"), Z(text(v["jetzt"]), fett=True), text(v["vor"]),
                               text(v["schnitt"]), aenderung, koepfe])
            pdf.tabelle(["Kategorie", monat, bericht.vormonat(monat), "Ø 6 Monate", "zum Vormonat", "volle Anteile"],
                        zeilen, [40, 24, 24, 26, 32, 36], {1, 2, 3, 4, 5}, hervorheben=gelb)
            pdf.absatz("Pro voller Anteil = Ausgaben der Kategorie ÷ (Summe der Anteile ÷ 100): so viel hat jemand mit "
                       "Anteil 100 gezahlt. Ein- und Auszüge verändern diese Zahl nicht – steigt sie, ist es wirklich "
                       "teurer geworden. Autos fehlen hier (dort wird nach km abgerechnet).")
        for titel, tabelle in bericht.wenn_alle_100_zeitraeume(buch, alle_monate, monat):
            pdf.ueberschrift(f"Wenn alle 100 eintragen würden ({titel})", 12)
            zeilen = [[Z(k, fett=k == "Gesamt"), "" if w["anteil"] is None else bericht.anteil_text(w["anteil"]),
                       anzeigen(w["tatsaechlich"]), anzeigen(w["wenn_alle"]),
                       Z(f"+{anzeigen(w['mehr'])}" if w["mehr"] else "–", ROT if w["mehr"] > 0 else DUNKEL, True),
                       f"+{bericht.prozent_text(w['prozent'])}" if w["prozent"] else ""]
                      for k, w in tabelle.items()]
            pdf.tabelle(["Kategorie", "Ø Anteil", "tatsächlich", "wenn alle 100", "Mehrkosten", "in %"],
                        zeilen, [44, 24, 28, 30, 30, 26], {1, 2, 3, 4, 5})
        pdf.absatz("Je niedriger jemand seinen Anteil einträgt, desto mehr zahlen alle anderen. Ø Anteil = Summe der "
                   "Anteile ÷ alle, die hier wohnen (ohne Eintrag = 0). Wenn alle 100 = Ausgaben ÷ alle, die hier "
                   "wohnen. Mehrkosten = so viel zahlt jemand mit 100 mehr. Durchschnitt pro Monat, nur "
                   "abgeschlossene Monate.")

    # --- Kontoauszug je Person, zusammengefasst: Personen hintereinander, ein Block nie geteilt ---
    if kontoauszuege and not vollstaendig:
        pdf.seite()
        pdf.ueberschrift(f"Kontoauszüge {name} (zusammengefasst)", 14)
        pdf.absatz("Selbst Ausgelegtes einzeln; Kostenanteile eine Zeile je Kategorie, Autokosten eine Zeile je "
                   "Fahrzeug. Jede einzelne Buchung steht im vollständigen Monatsbericht.")
        for n in personen:
            zeilen = [["", "", Z("Stand Ende Vormonat", fett=True), betrag_zelle(vorher[n], True)]]
            zeilen += [[z["art"], z["kategorie"], z["text"], veraenderung_zelle(z["betrag"])]
                       for z in bericht.kontoauszug_kurz(buch, n, monat, autos)]
            zeilen += [["", "", Z(f"Stand Ende {monat}", fett=True), betrag_zelle(nachher[n], True)]]
            hoehe = 12 + (len(zeilen) + 1) * 8 * 0.62 * 1.25           # Überschrift + Tabelle, großzügig geschätzt
            if pdf.will_page_break(hoehe) and pdf.get_y() > 60:
                pdf.seite()
            pdf.ueberschrift(n, 11)
            pdf.tabelle(["Art", "Kategorie", "Text", "Betrag"], zeilen, [24, 30, 104, 24], {3}, 8, umbrechen={2})

    # --- Kontoauszug je Person, vollständig: jede Person auf eigener Seite ---
    if kontoauszuege and vollstaendig:
        for n in personen:
            pdf.seite()
            pdf.ueberschrift(f"Kontoauszug {n} – {name}", 14)
            zeilen = [["", "", Z("Stand Ende Vormonat", fett=True), betrag_zelle(vorher[n], True)]]
            zeilen += [[p.art, p.kategorie, p.text, veraenderung_zelle(p.betrag)] for p in bericht.kontoauszug(buch, n, monat)]
            zeilen += [["", "", Z(f"Stand Ende {monat}", fett=True), betrag_zelle(nachher[n], True)]]
            pdf.tabelle(["Art", "Kategorie", "Text", "Betrag"], zeilen, [32, 34, 88, 28], {3}, 8)
    return _fertig(pdf)


def autoabrechnung_pdf(von: str, bis: str, fahrzeuge: list[tuple[str, object, dict]]) -> bytes:
    """Autoabrechnung für einen Zeitraum. fahrzeuge: [(Name, Ergebnis aus auto.py, Wirkung je Konto)].
    Bei mehreren Fahrzeugen zuerst eine Gesamtseite (Wirkung je Konto und Fahrzeug)."""
    namen = [n for n, _, _ in fahrzeuge]
    titel = (f"Autoabrechnung {namen[0]}" if len(namen) == 1 else "Autoabrechnung aller Fahrzeuge") + f" – {von} bis {bis}"
    pdf = _PDF(f"CoSpend – {titel}")
    if len(fahrzeuge) > 1:
        pdf.seite()
        pdf.ueberschrift(titel, 16)
        konten = sorted({k for _, _, w in fahrzeuge for k in w})
        zeilen = []
        for k in konten:
            werte = [w.get(k, Fraction(0)) for _, _, w in fahrzeuge]
            zeilen.append([k] + [veraenderung_zelle(b, leer=True) for b in werte] +
                          [veraenderung_zelle(sum(werte, Fraction(0)), True)])
        spalte = min(32, 130 / (len(namen) + 1))
        pdf.tabelle(["Konto"] + namen + ["Summe"], zeilen, [50] + [spalte] * (len(namen) + 1),
                    set(range(1, len(namen) + 2)))
        pdf.absatz("Plus = Gutschrift (z. B. wer getankt oder die Versicherung bezahlt hat), Minus = Kostenanteil.")
    for name, e, wirkung in fahrzeuge:
        pdf.seite()
        pdf.ueberschrift(f"Autoabrechnung {name} – {von} bis {bis}", 15)
        pdf.tabelle(["", ""], [["Gefahrene km", bericht.zahl_kurz(Fraction(e.gesamt_km).limit_denominator(10))],
                               ["Kosten (Tanken + Fixkosten-Anteile)", anzeigen(e.kostenpool)],
                               ["Preis pro km", f"{float(e.preis_pro_km):.4f} €".replace(".", ",")],
                               ["Verschleißpauschale gesamt", anzeigen(e.verschleiss) if e.verschleiss else "–"]],
                    [80, 40], {1})
        pdf.ueberschrift("Gefahrene km je Nutzer", 11)
        pdf.tabelle(["Nutzer (Person oder Kategorie)", "km"],
                    [[n, f"{float(km):.1f}".replace(".", ",").removesuffix(",0")]
                     for n, km in sorted(e.km.items(), key=lambda x: -x[1])], [80, 30], {1})
        pdf.ueberschrift("Wirkung auf die Kontostände", 11)
        pdf.tabelle(["Konto", "Wirkung"], [[k, veraenderung_zelle(b)] for k, b in sorted(wirkung.items())], [80, 36], {1})
        pdf.ueberschrift(f"Buchungen ({len(e.ausgaben)})", 11)
        pdf.tabelle(["Buchung", "bezahlt von", "Betrag", "verteilt"],
                    [[a.kommentar, a.ausgelegt_von, anzeigen(a.betrag), bericht.teile_kurz(a.teile)] for a in e.ausgaben],
                    [62, 28, 24, 68], {2}, 8)
        pdf.absatz("Km der Kategorien (z. B. Hausprojekt) werden nach deren Schlüssel auf alle verteilt. "
                   "Plus = Gutschrift (z. B. wer getankt hat), Minus = Kostenanteil.")
    return _fertig(pdf)
