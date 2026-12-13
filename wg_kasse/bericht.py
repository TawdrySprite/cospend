"""
bericht.py – Übersichten und Statistik.

Hier wird nichts Neues berechnet. Die Funktionen fassen die Posten aus logik.py nur
zusammen: nach Monat, Person und Kategorie. Genutzt von der Monatsansicht, der Statistik
und später vom Excel-Export.
"""

from decimal import ROUND_HALF_UP, Decimal
from fractions import Fraction
from io import BytesIO

from openpyxl import Workbook
from openpyxl.styles import Font, PatternFill
from openpyxl.utils import get_column_letter

from wg_kasse.logik import (
    DIREKT_VOM_KONTO, OHNE_KATEGORIE, SPENDENTOPF, AusSpendentopf, Kassenbuch, NachGewichten, NachSchluessel,
    Person, Posten, Teil, alle_posten, anzeigen, posten_aus_ausgabe, erwarteter_revolut_stand, gueltige_anteile, kontostaende, monat_von,
    naechster_monat,
)


def monate(von: str, bis: str) -> list[str]:
    """'2027-11', '2028-02' -> ['2027-11', '2027-12', '2028-01', '2028-02']"""
    ergebnis, m = [], von
    while m <= bis:
        ergebnis.append(m)
        m = naechster_monat(m)
    return ergebnis


def vormonat(monat: str) -> str:
    jahr, mon = int(monat[:4]), int(monat[5:])
    return f"{jahr - 1}-12" if mon == 1 else f"{jahr}-{mon - 1:02d}"


def posten_im_monat(buch: Kassenbuch, monat: str) -> list[Posten]:
    return [p for p in alle_posten(buch) if p.monat == monat]


def details(buch: Kassenbuch, monat: str) -> dict[str, dict]:
    """Pro Person: woraus sich die Veränderung im Monat zusammensetzt.
      ausgelegt   – was sie bezahlt hat (+)
      kategorien  – ihr Kostenanteil je Kategorie (−), Gutschriften aus Einnahmen (+)
      zahlungen   – eingezahlt (+) / erstattet (−)
      sonstiges   – Stornos, Umbuchungen
      summe       – die gesamte Veränderung"""
    ergebnis = {p.name: {"ausgelegt": Fraction(0), "kategorien": {}, "zahlungen": Fraction(0),
                         "sonstiges": Fraction(0), "summe": Fraction(0)} for p in buch.personen}
    for p in posten_im_monat(buch, monat):
        if p.konto == SPENDENTOPF:
            continue
        z = ergebnis[p.konto]
        if p.art == "ausgelegt":
            z["ausgelegt"] += p.betrag
        elif p.art in ("Kostenanteil", "Einnahme"):
            z["kategorien"][p.kategorie] = z["kategorien"].get(p.kategorie, Fraction(0)) + p.betrag
        elif p.art == "Zahlung":
            z["zahlungen"] += p.betrag
        else:
            z["sonstiges"] += p.betrag
        z["summe"] += p.betrag
    return ergebnis


def kontoauszug(buch: Kassenbuch, konto: str, monat: str) -> list[Posten]:
    """Alle Posten eines Kontos in einem Monat – der persönliche Kontoauszug."""
    return [p for p in posten_im_monat(buch, monat) if p.konto == konto]


def kontoauszug_kurz(buch: Kassenbuch, konto: str, monat: str, autos: dict | None = None) -> list[dict]:
    """Der Kontoauszug zusammengefasst (für den normalen Monatsbericht):
      - was die Person selbst ausgelegt hat: einzeln
      - Kostenanteile: EINE Zeile je Kategorie ("Anteil an 4 Ausgaben, zusammen 320,00 € – entspricht 6,9 %")
      - Autokosten: EINE Zeile je Fahrzeug ("160 von 800 km selbst gefahren, Kosten zusammen 205,80 €")
      - alles andere (Zahlungen, Einnahmen, Stornos, Umbuchungen): einzeln
    autos: {Fahrzeug-Kategorie: [{"name", "von", "bis", "km": {Nutzer: km}, "gesamt_km"}]} – die in diesem
    Monat gebuchten Autoabrechnungen. Die Summe aller Zeilen ist genau die Summe des vollen Kontoauszugs."""
    autos = autos or {}
    personen = {p.name for p in buch.personen}
    einzeln, gruppen = [], {}
    for a in buch.ausgaben:
        if a.monat != monat:
            continue
        anteil, betroffen = Fraction(0), False
        for p in posten_aus_ausgabe(a, buch):
            if p.konto != konto:
                continue
            if p.art == "ausgelegt":
                einzeln.append({"art": "ausgelegt", "kategorie": "" if a.kategorie == OHNE_KATEGORIE else a.kategorie,
                                "text": a.kommentar, "betrag": p.betrag})
            else:
                anteil += p.betrag
                betroffen = True
        if betroffen:
            g = gruppen.setdefault(a.kategorie, {"anzahl": 0, "gesamt": Fraction(0), "anteil": Fraction(0)})
            g["anzahl"] += 1
            g["gesamt"] += a.betrag
            g["anteil"] += anteil
    zusammen = []
    for kategorie, g in sorted(gruppen.items()):
        if kategorie in autos:
            stuecke = []
            for ab in autos[kategorie]:
                eigene = ab["km"].get(konto, Fraction(0))
                text = f"{ab['name']} ({ab['von']} bis {ab['bis']}): {zahl_kurz(Fraction(eigene).limit_denominator(10))} von " \
                       f"{zahl_kurz(Fraction(ab['gesamt_km']).limit_denominator(10))} km selbst gefahren"
                if any(n not in personen and km for n, km in ab["km"].items()):
                    text += ", dazu Anteil an den km für Kategorien (nach Schlüssel)"
                stuecke.append(text)
            text = "; ".join(stuecke) + f" – Kosten zusammen {anzeigen(g['gesamt'])}"
            zusammen.append({"art": "Auto", "kategorie": kategorie, "text": text, "betrag": g["anteil"]})
        else:
            prozent = -g["anteil"] / g["gesamt"] * 100 if g["gesamt"] else Fraction(0)
            text = (f"Anteil an {g['anzahl']} Ausgabe{'n' if g['anzahl'] != 1 else ''}, zusammen {anzeigen(g['gesamt'])}"
                    f" – entspricht {prozent_text(prozent)}")
            zusammen.append({"art": "Kostenanteil", "kategorie": kategorie, "text": text, "betrag": g["anteil"]})
    rest = [{"art": p.art, "kategorie": p.kategorie, "text": p.text, "betrag": p.betrag}
            for p in kontoauszug(buch, konto, monat) if p.art not in ("ausgelegt", "Kostenanteil")]
    return einzeln + zusammen + rest


def ausgaben_je_kategorie(buch: Kassenbuch, monatsliste: list[str]) -> dict[str, dict[str, Fraction]]:
    """Summe der Ausgaben je Kategorie und Monat. Stornierte Ausgaben zählen nicht mit.
    Mit dabei: Auszahlungen direkt vom Spendenkonto, wenn sie eine Kategorie haben.
    Nicht dabei: alles „ohne Kategorie“."""
    storniert = [s.original for s in buch.stornos]
    posten = [(a.kategorie, a.monat, a.betrag, a) for a in buch.ausgaben]
    posten += [(s.kategorie, monat_von(s.datum), -s.betrag, s) for s in buch.spenden if s.betrag < 0 and s.kategorie]
    ergebnis: dict[str, dict[str, Fraction]] = {}
    for kategorie, monat, betrag, eintrag in posten:
        if kategorie == OHNE_KATEGORIE or monat not in monatsliste or any(eintrag is o for o in storniert):
            continue
        zeile = ergebnis.setdefault(kategorie, {})
        zeile[monat] = zeile.get(monat, Fraction(0)) + betrag
    return dict(sorted(ergebnis.items()))


def kosten_pro_anteil(buch: Kassenbuch, monatsliste: list[str]) -> dict[str, dict]:
    """Ausgaben je Kategorie „pro voller Anteil“ – damit Ein- und Auszüge nicht wie Preissteigerungen aussehen.
        volle Anteile = Summe der im Monat gültigen Anteile ÷ 100   (100 = 1 Kopf, 50 = halber Kopf)
        pro voller Anteil = Ausgaben der Kategorie im Monat ÷ volle Anteile
    Es zählen ALLE Ausgaben der Kategorie (wie in „Ausgaben je Kategorie“), auch solche mit eigener Aufteilung.
    Nur Kategorien, für die es überhaupt Anteile gibt (also keine Fahrzeug-Kategorien: dort zählen km).
    Ergebnis: {Kategorie: {"werte": {Monat: Betrag oder None}, "koepfe": {Monat: volle Anteile}}}
    None = in dem Monat hat niemand einen Anteil (Teilen durch 0 geht nicht). Zum Schluss „Gesamt“ =
    Summe der Kategorien = was jemand mit 100 in allen Kategorien gezahlt hätte."""
    ausgaben = ausgaben_je_kategorie(buch, monatsliste)
    mit_anteilen = {a.kategorie for a in buch.anteile}
    ergebnis = {}
    for kategorie, betraege in ausgaben.items():
        if kategorie not in mit_anteilen:
            continue
        koepfe = {m: sum(gueltige_anteile(buch, kategorie, m).values(), Fraction(0)) / 100 for m in monatsliste}
        werte = {m: (betraege.get(m, Fraction(0)) / koepfe[m] if koepfe[m] else None) for m in monatsliste}
        ergebnis[kategorie] = {"werte": werte, "koepfe": koepfe}
    if ergebnis:
        gesamt = {}
        for m in monatsliste:
            teile = [z["werte"][m] for z in ergebnis.values() if z["werte"][m] is not None]
            gesamt[m] = sum(teile, Fraction(0)) if teile else None
        ergebnis["Gesamt"] = {"werte": gesamt, "koepfe": {}}
    return ergebnis


def wenn_alle_100(buch: Kassenbuch, monatsliste: list[str]) -> dict[str, dict]:
    """„Wenn alle 100 eintragen würden“ – je Kategorie, als Durchschnitt pro Monat über 'monatsliste'.
    Je Monat:
        Köpfe          = alle, die in dem Monat hier wohnen (wer keinen Anteil eingetragen hat, zählt mit 0)
        Ø Anteil       = Summe der Anteile ÷ Köpfe                     (z. B. 96,7 von 100)
        tatsächlich    = Ausgaben ÷ (Summe der Anteile ÷ 100)          (= „pro voller Anteil“)
        wenn alle 100  = Ausgaben ÷ Köpfe
    Monate, in denen niemand einen Anteil hat, zählen nicht mit. Alle Monate zählen gleich viel.
    mehr = tatsächlich − wenn alle 100: so viel zahlt jemand mit 100 mehr, weil andere weniger eintragen.
    Ergebnis: {Kategorie: {"anteil", "tatsaechlich", "wenn_alle", "mehr", "prozent", "monate"}}, zuletzt
    „Gesamt“ (Summe der Kategorien; ohne Ø Anteil). Nur Kategorien mit Anteilen (also keine Autos)."""
    ausgaben = ausgaben_je_kategorie(buch, monatsliste)
    mit_anteilen = {a.kategorie for a in buch.anteile}
    ergebnis = {}
    for kategorie, betraege in ausgaben.items():
        if kategorie not in mit_anteilen:
            continue
        anteile, tatsaechlich, wenn_alle = [], [], []
        for m in monatsliste:
            koepfe = sum(1 for p in buch.personen if p.wohnt_im(m))
            summe = sum(gueltige_anteile(buch, kategorie, m).values(), Fraction(0))
            if not koepfe or not summe:
                continue
            betrag = betraege.get(m, Fraction(0))
            anteile.append(summe / koepfe)
            tatsaechlich.append(betrag / (summe / 100))
            wenn_alle.append(betrag / koepfe)
        if anteile:
            ergebnis[kategorie] = _mehr({"anteil": durchschnitt(anteile), "tatsaechlich": durchschnitt(tatsaechlich),
                                         "wenn_alle": durchschnitt(wenn_alle), "monate": len(anteile)})
    if ergebnis:
        ergebnis["Gesamt"] = _mehr({"anteil": None, "monate": None,
                                    "tatsaechlich": sum((z["tatsaechlich"] for z in ergebnis.values()), Fraction(0)),
                                    "wenn_alle": sum((z["wenn_alle"] for z in ergebnis.values()), Fraction(0))})
    return ergebnis


def abgeschlossene_monate(alle_monate: list[str], bis: str) -> list[str]:
    """Die abgeschlossenen Monate bis einschließlich 'bis'. alle_monate endet mit dem offenen Monat, der noch
    unvollständig ist und deshalb nicht mitzählt. Ist noch gar nichts abgeschlossen: nur der Monat 'bis'."""
    return [m for m in alle_monate[:-1] if m <= bis] or [bis]


def wenn_alle_100_zeitraeume(buch: Kassenbuch, alle_monate: list[str], bis: str) -> list[tuple[str, dict]]:
    """[(Überschrift, Tabelle)] für die letzten 6 Monate und – wenn es mehr gibt – den ganzen Zeitraum."""
    monate = abgeschlossene_monate(alle_monate, bis)
    ergebnis = [(f"letzte 6 Monate – {zeitraum_text(monate[-6:])}", wenn_alle_100(buch, monate[-6:]))]
    if len(monate) > 6:
        ergebnis.append((f"ganzer Zeitraum – {zeitraum_text(monate)}", wenn_alle_100(buch, monate)))
    return ergebnis


def _mehr(z: dict) -> dict:
    z["mehr"] = z["tatsaechlich"] - z["wenn_alle"]
    z["prozent"] = z["mehr"] / z["wenn_alle"] * 100 if z["wenn_alle"] else None
    return z


def zeitraum_text(monatsliste: list[str]) -> str:
    """'seit November 2026 (4 Monate)' bzw. 'im Januar 2027 (1 Monat)'."""
    if not monatsliste:
        return ""
    n = len(monatsliste)
    return f"{'seit' if n > 1 else 'im'} {monat_lang(monatsliste[0])} ({n} Monat{'e' if n > 1 else ''})"


def vergleich(werte: dict[str, Fraction | None], monatsliste: list[str], bezug: str) -> dict:
    """Ein Wert im Monat 'bezug' verglichen mit dem Vormonat und dem Durchschnitt der 6 Monate davor.
    Monate ohne Wert (None) zählen beim Durchschnitt nicht mit. auffaellig = mehr als 25 % über dem Durchschnitt."""
    frueher = [w for w in [werte.get(m) for m in monatsliste if m < bezug][-6:] if w is not None]
    schnitt = durchschnitt(frueher) if frueher else None
    jetzt, vor = werte.get(bezug), werte.get(vormonat(bezug))
    return {"jetzt": jetzt, "vor": vor, "schnitt": schnitt,
            "aenderung": (jetzt - vor) / vor * 100 if jetzt is not None and vor else None,
            "auffaellig": jetzt is not None and bool(schnitt) and jetzt > schnitt * Fraction(5, 4)}


def staende_am_monatsende(buch: Kassenbuch, monatsliste: list[str]) -> dict[str, dict[str, Fraction]]:
    """Kontostand jedes Kontos am Ende jedes Monats: {monat: {konto: stand}}."""
    return {m: kontostaende(buch, m) for m in monatsliste}


def teilen_kontostaende(buch: Kassenbuch, monat: str) -> list[tuple[str, Fraction]]:
    """Für das Bild in der Gruppe: Kontostand jeder Person am Ende von 'monat', zuletzt der Spendentopf.
    Mit dabei ist, wer im Monat hier gewohnt hat oder noch einen Stand ≠ 0 hat
    (wer ausgezogen und endabgerechnet ist, steht auf 0 und fällt weg)."""
    stand = kontostaende(buch, monat)
    zeilen = [(p.name, stand[p.name]) for p in buch.personen if p.wohnt_im(monat) or stand[p.name] != 0]
    return zeilen + [(SPENDENTOPF, stand[SPENDENTOPF])]


def anteile_uebersicht(buch: Kassenbuch, monat: str, kategorien: list[str]) -> tuple[list[str], dict]:
    """Für das Anteile-Bild: wer in 'monat' hier wohnt, und je Kategorie
    {person: (anteil, prozent)} mit prozent = anteil ÷ Summe aller Anteile der Kategorie × 100.
    Beispiel: 10 Leute mit je 100 → je 10 %. Prozent ist exakt (Fraction), gerundet wird erst beim Anzeigen."""
    personen = [p.name for p in buch.personen if p.wohnt_im(monat) and (p.endabgerechnet is None or p.endabgerechnet > monat)]
    tabelle = {}
    for k in kategorien:
        anteile = {n: w for n, w in gueltige_anteile(buch, k, monat).items() if n in personen}
        summe = sum(anteile.values(), Fraction(0))
        tabelle[k] = {n: (anteile.get(n, Fraction(0)), anteile.get(n, Fraction(0)) / summe * 100 if summe else Fraction(0))
                      for n in personen}
    return personen, tabelle


def anteil_text(a: Fraction) -> str:
    """Fraction(290, 3) -> '96,7' (Ø Anteil, nur für die Anzeige gerundet)."""
    return prozent_text(a).removesuffix(" %").removesuffix(",0")


def prozent_text(p: Fraction) -> str:
    """Fraction(100, 9) -> '11,1 %' (nur für die Anzeige gerundet)."""
    return f"{Decimal(p.numerator) / Decimal(p.denominator):.1f} %".replace(".", ",")


MONATSNAMEN = ["Januar", "Februar", "März", "April", "Mai", "Juni", "Juli", "August", "September",
               "Oktober", "November", "Dezember"]


def monat_lang(monat: str) -> str:
    """'2027-01' -> 'Januar 2027'"""
    return f"{MONATSNAMEN[int(monat[5:]) - 1]} {monat[:4]}"


def durchschnitt(werte: list[Fraction]) -> Fraction:
    return sum(werte, Fraction(0)) / len(werte) if werte else Fraction(0)


# =============================================================================
# Texte
# =============================================================================

def zahl_kurz(f: Fraction) -> str:
    """Fraction(1234, 100) -> '12,34', Fraction(50) -> '50' (exakt, ohne Rundung)."""
    d = Decimal(f.numerator) / Decimal(f.denominator)
    return format(d.normalize(), "f").replace(".", ",")


def teile_kurz(teile: list[Teil]) -> str:
    """Kurzbeschreibung der Teile, z. B. '100 % Spendentopf' oder bei Autokosten '12,00 € Schlüssel Hausprojekt, 30,00 € nach km'."""
    stuecke = []
    for t in teile:
        v = t.verteilung
        wie = (f"Schlüssel {v.kategorie}" if isinstance(v, NachSchluessel) else
               "Spendentopf" if isinstance(v, AusSpendentopf) else "nach km")
        wieviel = f"{zahl_kurz(t.prozent)} %" if t.prozent is not None else anzeigen(t.betrag)
        stuecke.append(f"{wieviel} {wie}")
    return ", ".join(stuecke)


def wirkung_von_ausgaben(buch: Kassenbuch, ausgaben: list) -> dict[str, Fraction]:
    """Wie eine Gruppe von Ausgaben (z. B. eine Autoabrechnung) die Konten verändert –
    unabhängig davon, ob sie schon gebucht ist. {Konto: Änderung}, nur Konten ≠ 0."""
    nur_diese = Kassenbuch(personen=[Person(p.name, Fraction(0), p.eingezogen, p.ausgezogen, p.endabgerechnet)
                                     for p in buch.personen],
                           anteile=buch.anteile, ausgaben=list(ausgaben))
    return {k: b for k, b in kontostaende(nur_diese).items() if b != 0}


# =============================================================================
# Excel-Export
# =============================================================================

FORMAT_EURO = '#,##0.00 "€";[Red]-#,##0.00 "€"'
FORMAT_VERAENDERUNG = '[Color10]+#,##0.00 "€";[Red]-#,##0.00 "€";0.00 "€"'   # grün mit +, rot mit −


def _euro_zelle(blatt, zeile: int, spalte: int, betrag: Fraction, fett: bool = False, veraenderung: bool = False):
    """Schreibt einen Betrag (auf Cent gerundet, nur für die Anzeige) mit Euro-Format.
    veraenderung=True: mit Vorzeichen und farbig (wie in der Oberfläche)."""
    gerundet = (Decimal(betrag.numerator) / Decimal(betrag.denominator)).quantize(Decimal("0.01"), ROUND_HALF_UP)
    zelle = blatt.cell(zeile, spalte, float(gerundet))
    zelle.number_format = FORMAT_VERAENDERUNG if veraenderung else FORMAT_EURO
    if fett:
        zelle.font = Font(bold=True)
    return zelle


def _kopf(blatt, zeile: int, werte: list[str]):
    for i, w in enumerate(werte, start=1):
        zelle = blatt.cell(zeile, i, w)
        zelle.font = Font(bold=True)
        zelle.fill = PatternFill("solid", fgColor="E8ECF1")


def _breiten(blatt, breiten: list[int]):
    for i, b in enumerate(breiten, start=1):
        blatt.column_dimensions[get_column_letter(i)].width = b


def monatsuebersicht_excel(buch: Kassenbuch, monat: str, offen: bool, alle_monate: list[str],
                           details_blatt: bool = True, personen_blaetter: bool = True,
                           statistik_blatt: bool = True) -> bytes:
    """Die Monatsübersicht zum Verschicken (Plan Abschnitt 6) als Excel-Datei."""
    wb = Workbook()
    vorher, nachher = kontostaende(buch, vormonat(monat)), kontostaende(buch, monat)
    det = details(buch, monat)
    personen = [p.name for p in buch.personen
                if vorher[p.name] or nachher[p.name] or det[p.name]["summe"] or p.wohnt_im(monat)]

    # --- Blatt 1: Kontostände ---
    b = wb.active
    b.title = "Kontostände"
    b["A1"] = f"CoSpend – Monatsübersicht {monat}" + (" (Monat noch offen – vorläufig)" if offen else "")
    b["A1"].font = Font(bold=True, size=14)
    b["A2"] = "Plus = Guthaben, Minus = Schulden."
    # Reihenfolge: Vormonat · Veränderung · aktueller Stand (ganz rechts, fett)
    _kopf(b, 4, ["Person", "Stand Ende Vormonat", "Veränderung", f"Stand Ende {monat}"])
    z = 5
    for n in personen + [SPENDENTOPF]:
        b.cell(z, 1, n)
        _euro_zelle(b, z, 2, vorher[n])
        _euro_zelle(b, z, 3, nachher[n] - vorher[n], veraenderung=True)
        _euro_zelle(b, z, 4, nachher[n], fett=True)
        z += 1
    z += 1
    revolut = erwarteter_revolut_stand(buch, monat)
    b.cell(z, 1, f"Revolut-Konto Ende {monat} (Hauptkonto + Spenden-Unterkonto)").font = Font(bold=True)
    _euro_zelle(b, z, 4, revolut, fett=True)
    b.cell(z + 1, 1, "davon Spenden-Unterkonto")
    _euro_zelle(b, z + 1, 4, nachher[SPENDENTOPF])
    b.cell(z + 3, 1, "Hinweis: Die Beträge sind auf Cent gerundet. Das Programm rechnet exakt; die Summe der "
                     "gerundeten Werte kann daher um wenige Cent vom Revolut-Stand abweichen.").font = Font(italic=True)
    _breiten(b, [44, 20, 16, 20])

    # --- Blatt 2: Einträge des Monats ---
    b = wb.create_sheet("Ausgaben")
    storniert = [s.original for s in buch.stornos]
    ausgaben = [a for a in buch.ausgaben if a.monat == monat]
    _kopf(b, 1, ["Wer hat bezahlt", "Kategorie", "Betrag", "verteilt", "Kommentar"])
    z = 2
    for a in ausgaben:
        b.cell(z, 1, a.ausgelegt_von)
        b.cell(z, 2, a.kategorie)
        _euro_zelle(b, z, 3, a.betrag)
        b.cell(z, 4, teile_kurz(a.teile) or f"Schlüssel {a.kategorie}")
        b.cell(z, 5, (a.datum.strftime("%d.%m.%Y ") if a.datum else "") + a.kommentar +
               (" (später storniert)" if any(a is o for o in storniert) else ""))
        z += 1
    b.cell(z, 2, "Summe").font = Font(bold=True)
    _euro_zelle(b, z, 3, sum((a.betrag for a in ausgaben), Fraction(0)), fett=True)
    z += 2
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
        b.cell(z, 1, titel).font = Font(bold=True, size=12)
        z += 1
        _kopf(b, z, ["Datum", "Wer", "Betrag", "Text"])
        z += 1
        for e in eintraege:
            datum, wer, betrag, text = spalten(e)
            b.cell(z, 1, datum)
            b.cell(z, 2, wer)
            _euro_zelle(b, z, 3, betrag)
            b.cell(z, 4, text)
            z += 1
        z += 1
    _breiten(b, [18, 22, 14, 44, 36])

    # --- Blatt 3: Details ---
    if details_blatt:
        b = wb.create_sheet("Details")
        kategorien = sorted({k for n in personen for k in det[n]["kategorien"]})
        _kopf(b, 1, ["Person", "ausgelegt"] + kategorien + ["Zahlungen", "Sonstiges", "Veränderung"])
        for z, n in enumerate(personen, start=2):
            d = det[n]
            b.cell(z, 1, n)
            werte = [d["ausgelegt"]] + [d["kategorien"].get(k, Fraction(0)) for k in kategorien] + \
                    [d["zahlungen"], d["sonstiges"], d["summe"]]
            for s, w in enumerate(werte, start=2):
                if w:
                    _euro_zelle(b, z, s, w, fett=(s == len(werte) + 1), veraenderung=True)
        b.cell(len(personen) + 3, 1, "Kategorien: Minus = eigener Kostenanteil, Plus = Gutschrift aus Einnahmen. "
                                     "Sonstiges = Stornos, Umbuchungen.").font = Font(italic=True)
        _breiten(b, [18, 12] + [15] * len(kategorien) + [12, 12, 14])

    # --- Blatt 4: Statistik ---
    if statistik_blatt:
        b = wb.create_sheet("Statistik")
        bis_hier = [m for m in alle_monate if m <= monat]
        je_kat = ausgaben_je_kategorie(buch, bis_hier)
        _kopf(b, 1, ["Kategorie", monat, f"Vormonat ({vormonat(monat)})", "Ø 6 Monate davor", "zum Vormonat"])
        gelb = PatternFill("solid", fgColor="FFF3CD")
        gesamt: dict[str, Fraction] = {}
        for werte in je_kat.values():
            for m, w in werte.items():
                gesamt[m] = gesamt.get(m, Fraction(0)) + w
        for z, (name, werte) in enumerate(list(je_kat.items()) + [("Gesamt", gesamt)], start=2):
            jetzt, vor = werte.get(monat, Fraction(0)), werte.get(vormonat(monat), Fraction(0))
            schnitt = durchschnitt([werte.get(m, Fraction(0)) for m in bis_hier if m < monat][-6:])
            b.cell(z, 1, name).font = Font(bold=name == "Gesamt")
            _euro_zelle(b, z, 2, jetzt, fett=True)
            _euro_zelle(b, z, 3, vor)
            _euro_zelle(b, z, 4, schnitt)
            if vor:
                zelle = b.cell(z, 5, float((jetzt - vor) / vor))
                zelle.number_format = "+0%;-0%;0%"
            if schnitt > 0 and jetzt > schnitt * Fraction(5, 4):
                for s in range(1, 6):
                    b.cell(z, s).fill = gelb
        b.cell(len(je_kat) + 4, 1, "Gelb = mehr als 25 % über dem Durchschnitt der 6 Monate davor. "
                                   "Stornierte Ausgaben zählen nicht mit.").font = Font(italic=True)
        z = len(je_kat) + 6
        b.cell(z, 1, "Kosten pro voller Anteil").font = Font(bold=True, size=12)
        _kopf(b, z + 1, ["Kategorie", monat, f"Vormonat ({vormonat(monat)})", "Ø 6 Monate davor", "zum Vormonat",
                         f"volle Anteile {monat}"])
        z += 2
        for name, zeile in kosten_pro_anteil(buch, bis_hier).items():
            v = vergleich(zeile["werte"], bis_hier, monat)
            b.cell(z, 1, name).font = Font(bold=name == "Gesamt")
            for s, w in ((2, v["jetzt"]), (3, v["vor"]), (4, v["schnitt"])):
                if w is None:
                    b.cell(z, s, "–")
                else:
                    _euro_zelle(b, z, s, w, fett=s == 2)
            if v["aenderung"] is not None:
                b.cell(z, 5, float(v["aenderung"] / 100)).number_format = "+0%;-0%;0%"
            if monat in zeile["koepfe"]:
                b.cell(z, 6, float(zeile["koepfe"][monat])).number_format = "0.##"
            if v["auffaellig"]:
                for s in range(1, 7):
                    b.cell(z, s).fill = gelb
            z += 1
        b.cell(z + 1, 1, "Pro voller Anteil = Ausgaben der Kategorie ÷ (Summe der Anteile ÷ 100): so viel hat jemand "
                         "mit Anteil 100 gezahlt. Ein- und Auszüge verändern diese Zahl nicht.").font = Font(italic=True)
        z += 3
        for titel, tabelle in wenn_alle_100_zeitraeume(buch, alle_monate, monat):
            b.cell(z, 1, f"Wenn alle 100 eintragen würden ({titel})").font = Font(bold=True, size=12)
            _kopf(b, z + 1, ["Kategorie", "Ø Anteil", "tatsächlich", "wenn alle 100", "Mehrkosten für 100er", "in %"])
            z += 2
            for name, w in tabelle.items():
                b.cell(z, 1, name).font = Font(bold=name == "Gesamt")
                if w["anteil"] is not None:
                    b.cell(z, 2, float(w["anteil"])).number_format = "0.0"
                _euro_zelle(b, z, 3, w["tatsaechlich"])
                _euro_zelle(b, z, 4, w["wenn_alle"])
                _euro_zelle(b, z, 5, w["mehr"], fett=True)
                if w["prozent"] is not None:
                    b.cell(z, 6, float(w["prozent"] / 100)).number_format = "+0.0%;-0.0%;0.0%"
                z += 1
            z += 1
        b.cell(z, 1, "Ø Anteil = Summe der Anteile ÷ alle, die hier wohnen (ohne Eintrag = 0). Wenn alle 100 = "
                     "Ausgaben ÷ alle, die hier wohnen. Mehrkosten = so viel zahlt jemand mit 100 mehr, weil nicht "
                     "alle 100 haben. Durchschnitt pro Monat, nur abgeschlossene Monate.").font = Font(italic=True)
        _breiten(b, [26, 14, 18, 18, 14, 18])

    # --- Ein Blatt pro Person: persönlicher Kontoauszug ---
    if personen_blaetter:
        for n in personen:
            b = wb.create_sheet(n[:31])                     # Excel erlaubt höchstens 31 Zeichen
            b["A1"] = f"Kontoauszug {n} – {monat}"
            b["A1"].font = Font(bold=True, size=13)
            b["A3"] = "Stand Ende Vormonat"
            _euro_zelle(b, 3, 4, vorher[n])
            _kopf(b, 5, ["Art", "Kategorie", "Text", "Betrag"])
            z = 6
            for p in kontoauszug(buch, n, monat):
                b.cell(z, 1, p.art)
                b.cell(z, 2, p.kategorie)
                b.cell(z, 3, p.text)
                _euro_zelle(b, z, 4, p.betrag)
                z += 1
            b.cell(z + 1, 1, f"Stand Ende {monat}").font = Font(bold=True)
            _euro_zelle(b, z + 1, 4, nachher[n], fett=True)
            _breiten(b, [16, 22, 60, 14])

    puffer = BytesIO()
    wb.save(puffer)
    return puffer.getvalue()


def autoabrechnung_excel(fahrzeug_name: str, ergebnis, wirkung: dict[str, Fraction]) -> bytes:
    """Die Autoabrechnung eines Fahrzeugs zum Verschicken."""
    wb = Workbook()
    wb.active.title = "Autoabrechnung"
    _autoabrechnung_blatt(wb.active, fahrzeug_name, ergebnis, wirkung)
    puffer = BytesIO()
    wb.save(puffer)
    return puffer.getvalue()


def autoabrechnung_alle_excel(von: str, bis: str, ergebnisse: dict, wirkungen: dict[str, dict[str, Fraction]]) -> bytes:
    """Die Autoabrechnung ALLER Fahrzeuge: Blatt 'Gesamt' (Wirkung je Konto und Fahrzeug) + ein Blatt je Fahrzeug."""
    wb = Workbook()
    b = wb.active
    b.title = "Gesamt"
    b["A1"] = f"Autoabrechnung aller Fahrzeuge – {von} bis {bis}"
    b["A1"].font = Font(bold=True, size=14)
    b["A2"] = "Wirkung auf die Kontostände: Plus = Gutschrift (z. B. wer getankt hat), Minus = Kostenanteil."
    namen = list(ergebnisse)
    _kopf(b, 4, ["Konto"] + namen + ["Summe"])
    konten = sorted({k for w in wirkungen.values() for k in w})
    for z, konto in enumerate(konten, start=5):
        b.cell(z, 1, konto)
        summe = Fraction(0)
        for s, name in enumerate(namen, start=2):
            w = wirkungen[name].get(konto, Fraction(0))
            if w:
                _euro_zelle(b, z, s, w)
            summe += w
        _euro_zelle(b, z, len(namen) + 2, summe, fett=True)
    _breiten(b, [26] + [18] * len(namen) + [16])
    for name in namen:
        _autoabrechnung_blatt(wb.create_sheet(name[:31]), name, ergebnisse[name], wirkungen[name])
    puffer = BytesIO()
    wb.save(puffer)
    return puffer.getvalue()


def _autoabrechnung_blatt(b, fahrzeug_name: str, ergebnis, wirkung: dict[str, Fraction]):
    b["A1"] = f"Autoabrechnung {fahrzeug_name} – {ergebnis.von} bis {ergebnis.bis}"
    b["A1"].font = Font(bold=True, size=14)
    zeilen = [("Gefahrene km", None, f"{float(ergebnis.gesamt_km):g}"),
              ("Kosten (Tanken + Fixkosten-Anteile)", ergebnis.kostenpool, None),
              ("Preis pro km", None, f"{float(ergebnis.preis_pro_km):.4f} €".replace(".", ",")),
              ("Verschleißpauschale gesamt", ergebnis.verschleiss, None)]
    for z, (text, betrag, sonst) in enumerate(zeilen, start=3):
        b.cell(z, 1, text)
        if betrag is not None:
            _euro_zelle(b, z, 2, betrag)
        else:
            b.cell(z, 2, sonst)
    z = 9
    _kopf(b, z, ["Nutzer (Person oder Kategorie)", "km"])
    for name, km in sorted(ergebnis.km.items(), key=lambda x: -x[1]):
        z += 1
        b.cell(z, 1, name)
        b.cell(z, 2, round(float(km), 1))
    z += 2
    _kopf(b, z, ["Konto", "Wirkung auf den Kontostand"])
    for name, w in sorted(wirkung.items()):
        z += 1
        b.cell(z, 1, name)
        _euro_zelle(b, z, 2, w)
    z += 2
    _kopf(b, z, ["Buchung", "bezahlt von", "Betrag", "verteilt"])
    for a in ergebnis.ausgaben:
        z += 1
        b.cell(z, 1, a.kommentar)
        b.cell(z, 2, a.ausgelegt_von)
        _euro_zelle(b, z, 3, a.betrag)
        b.cell(z, 4, teile_kurz(a.teile))
    b.cell(z + 2, 1, "Km der Kategorien (z. B. Hausprojekt) werden nach deren Schlüssel auf alle verteilt. "
                     "Plus = Gutschrift (z. B. wer getankt hat), Minus = Kostenanteil.").font = Font(italic=True)
    _breiten(b, [44, 26, 14, 70])
