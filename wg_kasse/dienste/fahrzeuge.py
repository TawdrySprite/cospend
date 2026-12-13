"""
fahrzeuge.py – Fahrzeuge: Fahrtenbuch und Kosten eintragen, Vorschau, Autoabrechnung, Exporte.
"""

import json
from datetime import date
from fractions import Fraction

from wg_kasse import auto, bericht, datenbank as dbm, dokumente
from wg_kasse.auto import Fixkosten
from wg_kasse.logik import Fehler
from wg_kasse.monate import naechster_monat
from wg_kasse.vertrag import (
    AbrechnungDTO, AlleVorschauDTO, AutoBuchungDTO, AutoVorschauDTO, ErledigtDTO, FahrzeugDetailDTO,
    FahrzeugEintragDTO, FahrzeugUebersichtDTO,
)
from wg_kasse.dienste.eingaben import auto_eintrag_bauen, TEIL_TABELLE, monat_pruefen, StapelFehler
from wg_kasse.dienste.hilfen import _belegte, _eingerichtet_pruefen, _fahrzeug_dto, fahrzeug_namen, XLSX


def zeitraum_vorschlag(db, name: str) -> tuple[str, str]:
    """Nächster Abrechnungszeitraum eines Fahrzeugs: ab dem Monat nach der letzten Abrechnung
    (oder ab der ersten Fahrt) bis zum Ende dieses Kalenderquartals."""
    letzte = dbm.letzte_autoabrechnung(db, name)
    if letzte:
        von = naechster_monat(letzte["bis"])
    else:
        erste = db.execute("SELECT MIN(datum) AS d FROM fahrten WHERE fahrzeug = ?", (name,)).fetchone()["d"]
        von = erste[:7] if erste else dbm.startmonat(db)
    quartalsende = (int(von[5:]) - 1) // 3 * 3 + 3
    return von, f"{von[:4]}-{quartalsende:02d}"


def fahrzeuge(db) -> list[FahrzeugUebersichtDTO]:
    _eingerichtet_pruefen(db)
    liste = []
    for name in fahrzeug_namen(db):
        letzte = dbm.letzte_autoabrechnung(db, name)
        von, bis = zeitraum_vorschlag(db, name)
        liste.append(FahrzeugUebersichtDTO(name, letzte["bis"] if letzte else None, von, bis))
    return liste


def _vorschau_dto(buch, e) -> AutoVorschauDTO:
    return AutoVorschauDTO(von=e.von, bis=e.bis, km=dict(e.km), gesamt_km=e.gesamt_km, kostenpool=e.kostenpool,
                           preis_pro_km=e.preis_pro_km, verschleiss=e.verschleiss,
                           ausgaben=[AutoBuchungDTO(a.kommentar, a.ausgelegt_von, a.betrag) for a in e.ausgaben],
                           wirkung=bericht.wirkung_von_ausgaben(buch, e.ausgaben))


def _alle_ergebnisse(db, von: str, bis: str):
    """{Name: Autoabrechnung} und {Name: Fehlertext} für alle Fahrzeuge."""
    ergebnisse, fehler = {}, {}
    for name in fahrzeug_namen(db):
        try:
            dbm.auto_zeitraum_pruefen(db, name, von, bis)
            ergebnisse[name] = dbm.auto_vorschau(db, name, von, bis)
        except Fehler as f:
            fehler[name] = str(f)
    return ergebnisse, fehler


def alle_vorschau(db, von: str, bis: str) -> AlleVorschauDTO:
    monat_pruefen(von), monat_pruefen(bis)
    ergebnisse, fehler = _alle_ergebnisse(db, von, bis)
    buch = dbm.laden(db)
    dtos = {n: _vorschau_dto(buch, e) for n, e in ergebnisse.items()}
    gesamt = {}
    for e in dtos.values():
        for konto, w in e.wirkung.items():
            gesamt[konto] = gesamt.get(konto, Fraction(0)) + w
    return AlleVorschauDTO(von=von, bis=bis, ergebnisse=dtos, fehler=fehler, gesamt=gesamt)


def alle_abrechnen(db, von: str, bis: str) -> ErledigtDTO:
    dbm.auto_abrechnen_mehrere(db, fahrzeug_namen(db), monat_pruefen(von), monat_pruefen(bis))
    return ErledigtDTO(text=f"Alle Fahrzeuge für {von} bis {bis} abgerechnet und im Monat {bis} gebucht.")


def alle_export(db, von: str, bis: str, format: str) -> tuple[bytes, str, str]:
    """(Inhalt, Dateiname, Medientyp) – Excel oder PDF der gemeinsamen Autoabrechnung."""
    ergebnisse, fehler = _alle_ergebnisse(db, von, bis)
    if fehler:
        raise Fehler("Export nicht möglich: " + " · ".join(fehler.values()))
    buch = dbm.laden(db)
    wirkung = {n: bericht.wirkung_von_ausgaben(buch, e.ausgaben) for n, e in ergebnisse.items()}
    if format == "pdf":
        return (dokumente.autoabrechnung_pdf(von, bis, [(n, e, wirkung[n]) for n, e in ergebnisse.items()]),
                f"CoSpend_Autoabrechnung_alle_{von}_bis_{bis}.pdf", "application/pdf")
    return (bericht.autoabrechnung_alle_excel(von, bis, ergebnisse, wirkung),
            f"CoSpend_Autoabrechnung_alle_{von}_bis_{bis}.xlsx", XLSX)


def fahrzeug(db, name: str) -> FahrzeugDetailDTO:
    _eingerichtet_pruefen(db)
    fz, fahrten, _, _, _ = dbm.auto_daten(db, name)
    z = db.execute("SELECT * FROM fahrzeuge WHERE name = ?", (name,)).fetchone()
    letzte = dbm.letzte_autoabrechnung(db, name)
    von, bis = zeitraum_vorschlag(db, name)
    fehler = None
    try:
        auto.km_je_fahrt(fz, fahrten)
    except Fehler as f:
        fehler = str(f)
    return FahrzeugDetailDTO(
        fz=_fahrzeug_dto(z, loeschbar=dbm.fahrzeug_loeschbar(db, name)), abgerechnet_bis=letzte["bis"] if letzte else "", vorschlag_von=von, vorschlag_bis=bis,
        letzter_km=max((f.km_ende for f in fahrten), default=fz.km_start),
        abrechnungen=[AbrechnungDTO(a["id"], a["von"], a["bis"], a["erstellt_am"]) for a in db.execute(
            "SELECT * FROM auto_abrechnungen WHERE fahrzeug = ? ORDER BY von", (name,))],
        fahrtenbuch_fehler=fehler)


def fahrzeug_eintraege(db, name: str, teil: str) -> list[FahrzeugEintragDTO]:
    """Gespeicherte Einträge eines Teils (fahrten, tankungen, fixkosten, sonstige), neueste oben."""
    if teil not in TEIL_TABELLE:
        raise Fehler(f"Unbekannter Teil '{teil}'.")
    fz, fahrten, _, _, _ = dbm.auto_daten(db, name)
    letzte = dbm.letzte_autoabrechnung(db, name)
    bis = letzte["bis"] if letzte else ""
    km_je_fahrt = {}
    if teil == "fahrten":
        try:
            km_je_fahrt = {(f.datum, f.km_ende): km for f, km in auto.km_je_fahrt(fz, fahrten)}
        except Fehler:
            pass
    ergebnis = []
    for z in dbm.auto_eintraege(db, name, TEIL_TABELLE[teil]):
        if teil == "fahrten":
            km = km_je_fahrt.get((date.fromisoformat(z["datum"]), z["km_ende"]))
            ergebnis.append(FahrzeugEintragDTO(
                id=z["id"], loeschbar=z["datum"][:7] > bis, datum=z["datum"], km_ende=z["km_ende"],
                km_anfang=z["km_ende"] - km if km is not None else None, gefahren=km,
                mitfahrer=json.loads(z["mitfahrer"])))
        elif teil == "fixkosten":
            fk = Fixkosten(z["bezeichnung"], Fraction(z["betrag"]), z["bezahlt_von"], z["gueltig_von"], z["gueltig_bis"])
            ergebnis.append(FahrzeugEintragDTO(
                id=z["id"], loeschbar=z["gueltig_von"] > bis, bezeichnung=z["bezeichnung"], betrag=fk.betrag,
                bezahlt_von=z["bezahlt_von"], gueltig_von=z["gueltig_von"], gueltig_bis=z["gueltig_bis"],
                rest=auto.offener_rest(fk, bis or "0000-00")))
        else:
            ergebnis.append(FahrzeugEintragDTO(
                id=z["id"], loeschbar=z["datum"][:7] > bis, datum=z["datum"], betrag=Fraction(z["betrag"]),
                bezahlt_von=z["bezahlt_von"], kommentar=z.get("kommentar") or "",
                bezeichnung=z.get("bezeichnung") or ""))
    return ergebnis[::-1]                                       # neueste oben


def fahrzeug_eintragen(db, name: str, teil: str, monat: str, zeilen: list[dict]) -> ErledigtDTO:
    """Eine Fahrzeug-Tabelle speichern – ganz oder gar nicht (wie die Masken)."""
    if teil not in TEIL_TABELLE:
        raise Fehler(f"Unbekannter Teil '{teil}'.")
    belegt = _belegte(zeilen)
    if not belegt:
        raise Fehler("Die Tabelle ist leer.")
    eintraege, fehler = [], {}
    for i in belegt:
        try:
            eintraege.append(auto_eintrag_bauen(teil, zeilen[i], monat))
        except Fehler as f:
            fehler[i] = str(f)
    if fehler:
        raise StapelFehler(fehler)
    try:
        anzahl = len(dbm.auto_stapel_eintragen(db, name, eintraege))
    except StapelFehler as f:
        raise StapelFehler({belegt[i]: text for i, text in f.zeilen.items()}) from None
    return ErledigtDTO(anzahl=anzahl)


def fahrzeug_eintrag_loeschen(db, tabelle: str, nr: int) -> ErledigtDTO:
    dbm.auto_eintrag_loeschen(db, tabelle, nr, "")
    return ErledigtDTO(text="Eintrag gelöscht.")


def fahrzeug_vorschau(db, name: str, von: str, bis: str) -> AutoVorschauDTO:
    """Vorschau der Abrechnung (nichts wird gespeichert) – mit denselben Prüfungen wie beim Buchen."""
    monat_pruefen(von), monat_pruefen(bis)
    dbm.auto_zeitraum_pruefen(db, name, von, bis)
    return _vorschau_dto(dbm.laden(db), dbm.auto_vorschau(db, name, von, bis))


def fahrzeug_abrechnen(db, name: str, von: str, bis: str) -> ErledigtDTO:
    ergebnis = dbm.auto_abrechnen(db, name, monat_pruefen(von), monat_pruefen(bis))
    return ErledigtDTO(text=f"{name}: {von} bis {bis} abgerechnet – {len(ergebnis.ausgaben)} Buchungen im "
                            f"Monat {bis}.", anzahl=len(ergebnis.ausgaben))


def fahrzeug_aufheben(db, name: str, grund: str) -> ErledigtDTO:
    dbm.auto_abrechnung_aufheben(db, name, grund)
    return ErledigtDTO(text=f"{name}: letzte Abrechnung aufgehoben.")


def fahrzeug_export(db, name: str, von: str, bis: str, format: str) -> tuple[bytes, str, str]:
    ergebnis = dbm.auto_vorschau(db, name, von, bis)
    wirkung = bericht.wirkung_von_ausgaben(dbm.laden(db), ergebnis.ausgaben)
    if format == "pdf":
        return (dokumente.autoabrechnung_pdf(von, bis, [(name, ergebnis, wirkung)]),
                f"CoSpend_Autoabrechnung_{name}_{von}_bis_{bis}.pdf", "application/pdf")
    return (bericht.autoabrechnung_excel(name, ergebnis, wirkung),
            f"CoSpend_Autoabrechnung_{name}_{von}_bis_{bis}.xlsx", XLSX)
