"""
berichte.py – Monatsbericht, Excel- und PDF-Export, Bilder zum Teilen und die Statistik.
"""

from fractions import Fraction

from wg_kasse import bericht, datenbank as dbm, dokumente
from wg_kasse.logik import Fehler, kontostaende, SPENDENTOPF
from wg_kasse.monate import monate_von_bis, vormonat
from wg_kasse.vertrag import (
    Alle100TabelleDTO, Alle100ZeileDTO, BuchungDTO, DetailDTO, EintragsRefDTO, MonatsberichtDTO, PostenDTO,
    ProAnteilZeileDTO, StatistikDTO, StatZeileDTO, StornoDTO,
)
from wg_kasse.dienste.eingaben import monat_pruefen, NichtGefunden
from wg_kasse.dienste.hilfen import ausgabe_aufteilung, _eingerichtet_pruefen, _text, verteil_kategorien, XLSX


def monatsbericht(db, monat: str | None) -> MonatsberichtDTO:
    _eingerichtet_pruefen(db)
    offen_ab = dbm.offener_monat(db)
    monat = monat_pruefen(monat or offen_ab)
    buch = dbm.laden(db)
    vorher = kontostaende(buch, vormonat(monat))
    nachher = kontostaende(buch, monat)
    det = bericht.details(buch, monat)
    personen = [p.name for p in buch.personen
                if vorher[p.name] or nachher[p.name] or det[p.name]["summe"] or p.wohnt_im(monat)]
    kategorien = sorted({k for name in personen for k in det[name]["kategorien"]})

    def buchung(tabelle, z) -> BuchungDTO:
        felder = {k: (Fraction(v) if k == "betrag" else _text(v) if k != "id" else v)
                  for k, v in z.items() if k in BuchungDTO.__dataclass_fields__}
        if tabelle == "ausgaben":
            felder["aufteilung"], felder["spende"] = ausgabe_aufteilung(z["teile"])
        return BuchungDTO(**felder)

    return MonatsberichtDTO(
        monat=monat, offen=monat >= offen_ab, letzter=dbm.letzter_abschluss(db), personen=personen,
        vorher=vorher, nachher=nachher,
        details={n: DetailDTO(**{k: det[n][k] for k in ("ausgelegt", "kategorien", "zahlungen", "sonstiges", "summe")})
                 for n in personen},
        kategorien=kategorien,
        eintraege={t: [buchung(t, z) for z in dbm.eintraege_im_monat(db, t, monat)]
                   for t in ("ausgaben", "zahlungen", "spenden", "einnahmen")},
        stornos=[StornoDTO(z["id"], z["tabelle"], z["eintrag"], z["grund"], z["monat"], z["datum"])
                 for z in db.execute("SELECT * FROM stornos WHERE monat = ? ORDER BY id", (monat,))],
        stornierte=[EintragsRefDTO(t, n) for t, n in sorted(dbm.stornierte(db))],
        kontoauszuege={n: [PostenDTO(p.art, p.kategorie or "", p.text or "", p.betrag)
                           for p in bericht.kontoauszug(buch, n, monat)] for n in personen})


def _autos_im_monat(db, monat: str) -> dict:
    """Die im Monat gebuchten Autoabrechnungen (gebucht wird im Monat 'bis'), je Fahrzeug-Kategorie –
    mit den km je Nutzer, für die zusammengefassten Kontoauszüge."""
    autos = {}
    for z in db.execute("SELECT a.*, f.kategorie FROM auto_abrechnungen a JOIN fahrzeuge f ON f.name = a.fahrzeug "
                        "WHERE a.bis = ? ORDER BY a.id", (monat,)):
        try:
            e = dbm.auto_vorschau(db, z["fahrzeug"], z["von"], z["bis"])
        except Fehler:
            continue                                       # dann eben ohne km-Angabe (Zeile bleibt richtig)
        autos.setdefault(z["kategorie"], []).append({"name": z["fahrzeug"], "von": z["von"], "bis": z["bis"],
                                                     "km": e.km, "gesamt_km": e.gesamt_km})
    return autos


def monat_excel(db, monat: str, details: bool, personen: bool, statistik: bool) -> tuple[bytes, str, str]:
    offen_ab = dbm.offener_monat(db)
    inhalt = bericht.monatsuebersicht_excel(
        dbm.laden(db), monat_pruefen(monat), offen=monat >= offen_ab,
        alle_monate=monate_von_bis(dbm.startmonat(db), offen_ab),
        details_blatt=details, personen_blaetter=personen, statistik_blatt=statistik)
    return inhalt, f"CoSpend_Monatsuebersicht_{monat}.xlsx", XLSX


def monat_pdf(db, monat: str, details: bool, personen: bool, statistik: bool,
              vollstaendig: bool) -> tuple[bytes, str, str]:
    offen_ab = dbm.offener_monat(db)
    inhalt = dokumente.monatsbericht_pdf(
        dbm.laden(db), monat_pruefen(monat), offen=monat >= offen_ab,
        alle_monate=monate_von_bis(dbm.startmonat(db), offen_ab), details=details, kontoauszuege=personen,
        statistik=statistik, vollstaendig=vollstaendig, autos=_autos_im_monat(db, monat))
    return inhalt, f"CoSpend_Monatsbericht_{'vollstaendig_' if vollstaendig else ''}{monat}.pdf", "application/pdf"


def bild(db, art: str, monat: str) -> tuple[bytes, str, str]:
    """PNG-Bild für die Gruppe: 'kontostaende' oder 'anteile'."""
    offen_ab = dbm.offener_monat(db)
    buch = dbm.laden(db)
    monat_pruefen(monat)
    if art == "kontostaende":
        inhalt = dokumente.kontostaende_bild(buch, monat, vorlaeufig=monat >= offen_ab)
    elif art == "anteile":
        inhalt = dokumente.anteile_bild(buch, monat, verteil_kategorien(db),
                                       alle_monate=monate_von_bis(dbm.startmonat(db), offen_ab))
    else:
        raise NichtGefunden(f"Unbekanntes Bild '{art}'.")
    name = {"kontostaende": "Kontostaende", "anteile": "Anteile"}[art]
    return inhalt, f"CoSpend_{name}_{monat}.png", "image/png"


def statistik(db) -> StatistikDTO:
    _eingerichtet_pruefen(db)
    offen_ab = dbm.offener_monat(db)
    alle = monate_von_bis(dbm.startmonat(db), offen_ab)
    anzeige = alle[-12:]
    bezug = dbm.letzter_abschluss(db) or offen_ab          # Vergleichsmonat: zuletzt abgeschlossen
    buch = dbm.laden(db)

    def zeile(name, werte) -> StatZeileDTO:
        frueher = [werte.get(m, Fraction(0)) for m in alle if m < bezug][-6:]
        schnitt = bericht.durchschnitt(frueher)
        jetzt, vor = werte.get(bezug, Fraction(0)), werte.get(vormonat(bezug), Fraction(0))
        return StatZeileDTO(name=name, werte=[werte.get(m, Fraction(0)) for m in anzeige], schnitt=schnitt,
                            aenderung=(jetzt - vor) / vor * 100 if vor else None,
                            auffaellig=schnitt > 0 and jetzt > schnitt * Fraction(5, 4))

    je_kategorie = bericht.ausgaben_je_kategorie(buch, alle)
    gesamt = {}
    for werte in je_kategorie.values():
        for m, b in werte.items():
            gesamt[m] = gesamt.get(m, Fraction(0)) + b
    pro_anteil = []
    for k, z in bericht.kosten_pro_anteil(buch, alle).items():
        v = bericht.vergleich(z["werte"], alle, bezug)
        pro_anteil.append(ProAnteilZeileDTO(name=k, werte=[z["werte"][m] for m in anzeige],
                                            koepfe=[z["koepfe"].get(m) for m in anzeige], schnitt=v["schnitt"],
                                            aenderung=v["aenderung"], auffaellig=v["auffaellig"]))
    alle_100 = [Alle100TabelleDTO(titel, {k: Alle100ZeileDTO(z["anteil"], z["tatsaechlich"], z["wenn_alle"], z["mehr"],
                                                             z["prozent"], z["monate"]) for k, z in tabelle.items()})
                for titel, tabelle in bericht.wenn_alle_100_zeitraeume(buch, alle, bezug)]
    return StatistikDTO(anzeige=anzeige, offen_ab=offen_ab, bezug=bezug,
                        zeilen=[zeile(k, w) for k, w in je_kategorie.items()], gesamt=zeile("Gesamt", gesamt),
                        staende=bericht.staende_am_monatsende(buch, anzeige),
                        konten=[p.name for p in buch.personen if p.endabgerechnet is None] + [SPENDENTOPF],
                        pro_anteil=pro_anteil, alle_100=alle_100)
