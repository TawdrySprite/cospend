"""
dienste.py – Die Logikschicht (seit v2.0): jeder Anwendungsfall von CoSpend als eine Funktion.

Schichten (von außen nach innen):
    Oberfläche (ui/)  ->  REST-API (api/)  ->  HIER: Logik (dienste.py)  ->  Datenzugriff (datenbank.py)
                                                       Rechenregeln: logik.py, auto.py, bericht.py

Jede Funktion bekommt die offene Datenbank-Verbindung 'db' und einfache Werte (meist Text, wie er
eingetippt wurde), prüft und rechnet, und gibt ein DTO aus vertrag.py zurück. Bei einem Problem
gibt es einen Fehler (logik.Fehler) mit einem verständlichen Text – gespeichert wird dann nichts.

Was hier NICHT passiert: HTML, Formulare, JSON, HTTP. Das machen die Schichten darüber.
"""

import json
import re
from datetime import date
from fractions import Fraction
from pathlib import Path

from wg_kasse import auto, bericht, dokumente
from wg_kasse import datenbank as dbm
from wg_kasse.auto import Fahrt, Fahrzeug, Fixkosten, SonstigeKosten, Tankung
from wg_kasse.logik import (
    DIREKT_VOM_KONTO, OHNE_KATEGORIE, SPENDENTOPF, AusSpendentopf, Ausgabe, Einnahme, Fehler,
    Spende, Teil, Zahlung, anzeigen, erwarteter_revolut_stand, euro, gueltige_anteile, kontostaende,
    kontrolle, naechster_monat,
)
from wg_kasse.vertrag import (
    Alle100TabelleDTO, Alle100ZeileDTO, AbrechnungDTO, AlleVorschauDTO, AnteilAenderungDTO, AnteileDTO,
    AuswahlDTO, AutoBuchungDTO, AutoVorschauDTO, BuchungDTO, DetailDTO, EinrichtungDTO, EintragsRefDTO,
    ErledigtDTO, FahrzeugDetailDTO, FahrzeugDTO, FahrzeugEintragDTO, FahrzeugUebersichtDTO, KategorieDTO,
    KontobuchDTO, KontobuchZeileDTO, KontoZeileDTO, MaskeDTO, MaskenEintragDTO, MonatsberichtDTO, PersonDTO,
    PersonenDTO, PersonZeileDTO, PostenDTO, ProAnteilZeileDTO, ProtokollDTO, ProtokollZeileDTO, SicherungDTO,
    StatistikDTO, StatusDTO, StatZeileDTO, StornoDTO, StornoVorschauDTO, UebersichtDTO,
)

StapelFehler = dbm.StapelFehler          # Fehler in einzelnen Zeilen einer Eingabetabelle: .zeilen = {Nr: Text}

MASKEN = ("ausgaben", "geldeingaenge", "spendeneinnahmen", "spendenausgaben")
FAHRZEUG_TEILE = {"fahrten": "fahrten", "tankungen": "tankungen", "fixkosten": "fixkosten",
                  "sonstige": "sonstige_fahrzeugkosten"}
MONATSWEISE = ("fahrten", "tankungen", "sonstige")   # nur Monat über der Tabelle, kein Datum pro Zeile
GEBER_VORSCHLAEGE = ["GmbH", "Verein"]                 # die häufigsten Geldgeber außer Personen (Daniel)


class NichtGefunden(Exception):
    """Etwas, das es nicht gibt (z. B. ein unbekanntes Bild) – die API antwortet mit 404."""


class FehlerMitFeldern(Fehler):
    """Mehrere Meldungen auf einmal, z. B. falsche Felder in der Anteile-Tabelle."""
    def __init__(self, meldungen: list[str], felder: list[str]):
        self.meldungen, self.felder = meldungen, felder
        super().__init__(" · ".join(meldungen))


# =============================================================================
# Eingaben lesen (Text -> Formular aus logik.py / auto.py)
# =============================================================================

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
    Spendenausgaben:  Person -> Ausgabe 100 % Spendentopf (mit Tag) · „Spendenkonto (direkt)“ -> Spende mit Minus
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
            raise Fehler("Was direkt vom Spendenkonto bezahlt wurde, gehört unter Spendenausgaben.")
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
    if str(z.get("spende") or "").strip() not in ("", "nein"):      # alte Maske (bis v2.0) – nicht still umdeuten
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


def protokoll_lesbar(json_text: str | None) -> str:
    """Alt/Neu im Protokoll lesbar machen: {"betrag": "1234/100", "person": "Ben"} -> 'Betrag: 12,34 € · Person: Ben'.
    Beträge werden nur für die Anzeige gerundet; in der Datenbank steht weiter der exakte Wert."""
    if not json_text:
        return ""
    try:
        wert = json.loads(json_text)
    except ValueError:
        return json_text
    if not isinstance(wert, dict):
        return str(wert)
    teile = []
    for k, v in wert.items():
        if k == "id" or v in (None, "", "[]"):
            continue
        if k in {"betrag", "startsaldo", "revolut_soll", "rest_an_spendentopf", "kostenpool"} and isinstance(v, str):
            try:
                v = anzeigen(Fraction(v))
            except (ValueError, ZeroDivisionError):
                pass
        elif k == "teile" and isinstance(v, str):
            try:
                v = bericht.teile_kurz(dbm.teile_aus_json(v))
            except (ValueError, KeyError, Fehler):
                pass
        elif k == "mitfahrer" and isinstance(v, str):
            v = v.replace('"', "").strip("[]")
        teile.append(f"{k.replace('_', ' ').capitalize()}: {v}")
    return " · ".join(teile)


def nur_aus_spendentopf(teile_json: str) -> bool:
    """Trägt der Spendentopf die ganze Ausgabe? (= Haken „aus Spenden erstatten“)"""
    teile = dbm.teile_aus_json(teile_json or "[]")
    return len(teile) == 1 and isinstance(teile[0].verteilung, AusSpendentopf)


def ausgabe_aufteilung(teile_json: str) -> tuple[str, bool]:
    """Wer trägt die Kosten einer Ausgabe? Für die Spalte im Monatsbericht. Ergebnis: (Text, ist Spende)
        keine Teile (Normalfall)    -> „alle nach Anteilen“   (Schlüssel der Kategorie)
        100 % Spendentopf           -> „Spende – Spendentopf erstattet“   (dieselbe Prüfung wie die
                                        Listen unter „Eintragen“: nur_aus_spendentopf)
        sonst (z. B. Autoabrechnung) -> Kurzbeschreibung wie in Excel/PDF, z. B. „50 € nach km“"""
    if nur_aus_spendentopf(teile_json):
        return "Spende – Spendentopf erstattet", True
    teile = dbm.teile_aus_json(teile_json or "[]")
    return (bericht.teile_kurz(teile) if teile else "alle nach Anteilen"), False


# =============================================================================
# Hilfen
# =============================================================================

def verbindung(db_pfad: str):
    """Datenbank öffnen (und das Schema bei Bedarf aktualisieren). Die API holt sich die Verbindung hier –
    sie kennt datenbank.py nicht."""
    return dbm.oeffnen(db_pfad)


def eingerichtet(db) -> bool:
    return dbm.einstellung(db, "startmonat") is not None


def _eingerichtet_pruefen(db):
    if not eingerichtet(db):
        raise Fehler("Die Kasse ist noch nicht eingerichtet (Startmonat fehlt).")


def offene_personen(db) -> list[str]:
    return [p.name for p in dbm.laden(db).personen if p.endabgerechnet is None]


def alle_personen(db) -> list[str]:
    return [p.name for p in dbm.laden(db).personen]


def verteil_kategorien(db) -> list[str]:
    """Kategorien für Ausgaben, Einnahmen und Anteile – ohne die Fahrzeug-Kategorien
    (die sind nur das Etikett der Autoabrechnung)."""
    fahrzeug = dbm.fahrzeug_kategorien_liste(db)
    return [k for k in dbm.aktive_kategorien(db) if k not in fahrzeug]


def fahrzeug_namen(db) -> list[str]:
    return [z["name"] for z in db.execute("SELECT name FROM fahrzeuge ORDER BY rowid")]


def _monate_bis(db, grenze: str) -> list[str]:
    monate, m = [], dbm.startmonat(db)
    while m <= grenze:
        monate.append(m)
        m = naechster_monat(m)
    return monate


def sicherungsordner(db_pfad: str) -> str:
    return str(Path(db_pfad).parent / "sicherungen")


def _text(v) -> str:
    return "" if v is None else str(v)


# =============================================================================
# Status und Auswahllisten
# =============================================================================

def status(db, version: str = "") -> StatusDTO:
    if not eingerichtet(db):
        return StatusDTO(eingerichtet=False, version=version)
    offen = dbm.offener_monat(db)
    return StatusDTO(eingerichtet=True, startmonat=dbm.startmonat(db), offener_monat=offen,
                     letzter_abschluss=dbm.letzter_abschluss(db), fahrzeuge=fahrzeug_namen(db),
                     monate=_monate_bis(db, offen), monate_mit_naechstem=_monate_bis(db, naechster_monat(offen)),
                     version=version)


def geber_vorschlaege(db) -> list[str]:
    """Vorschläge für „Von wem“: Personen, GmbH, Verein und Namen, die schon einmal eingetragen wurden."""
    frueher = [z[0] for z in db.execute(
        "SELECT von FROM einnahmen UNION SELECT spender FROM spenden WHERE betrag NOT LIKE '-%'") if z[0]]
    liste = offene_personen(db) + GEBER_VORSCHLAEGE + sorted(frueher, key=str.casefold)
    return list(dict.fromkeys(liste))                     # doppelte weg, Reihenfolge bleibt


def auswahl(db) -> AuswahlDTO:
    if not eingerichtet(db):
        return AuswahlDTO([], [], [], [], [])
    return AuswahlDTO(offene_personen=offene_personen(db), alle_personen=alle_personen(db),
                      verteil_kategorien=verteil_kategorien(db),
                      fahrtenbuch_kategorien=dbm.fahrtenbuch_kategorien(db),
                      geber_vorschlaege=geber_vorschlaege(db),
                      fahrzeug_kategorien=[k for k in dbm.aktive_kategorien(db)
                                           if k in dbm.fahrzeug_kategorien_liste(db)])


# =============================================================================
# Übersicht, Abschluss, Sicherung
# =============================================================================

def _gespeicherte(db, art: str, monat: str) -> list[MaskenEintragDTO]:
    """Gespeicherte Einträge einer Maske in einheitlicher Form (Felder wie die Spalten der Maske).
    Die zuletzt eingetragenen stehen oben."""
    zeilen = []
    if art in ("ausgaben", "spendenausgaben"):
        # Ausgaben „100 % Spendentopf“ sind Spendenausgaben, alle anderen normale Ausgaben
        for z in dbm.eintraege_im_monat(db, "ausgaben", monat):
            if nur_aus_spendentopf(z["teile"]) == (art == "spendenausgaben"):
                zeilen.append(MaskenEintragDTO(
                    id=z["id"], tabelle="ausgaben", wer=z["ausgelegt_von"],
                    kategorie="" if z["kategorie"] == OHNE_KATEGORIE else z["kategorie"],
                    betrag=Fraction(z["betrag"]), datum=z["datum"] or "", kommentar=z["kommentar"]))
    if art == "spendenausgaben":
        for z in dbm.eintraege_im_monat(db, "spenden", monat):
            if Fraction(z["betrag"]) < 0:
                zeilen.append(MaskenEintragDTO(
                    id=z["id"], tabelle="spenden", wer=DIREKT_VOM_KONTO, kategorie=z["kategorie"] or "",
                    betrag=-Fraction(z["betrag"]), datum=z["datum"], kommentar=z["zweck"]))
    if art == "spendeneinnahmen":
        for z in dbm.eintraege_im_monat(db, "spenden", monat):
            if Fraction(z["betrag"]) > 0:
                zeilen.append(MaskenEintragDTO(id=z["id"], tabelle="spenden", datum=z["datum"],
                                               betrag=Fraction(z["betrag"]), spender=z["spender"], zweck=z["zweck"]))
    if art == "geldeingaenge":
        for z in dbm.eintraege_im_monat(db, "zahlungen", monat):
            zeilen.append(MaskenEintragDTO(id=z["id"], tabelle="zahlungen", datum=z["datum"], von=z["person"],
                                           betrag=Fraction(z["betrag"]), notiz=z["notiz"]))
        for z in dbm.eintraege_im_monat(db, "einnahmen", monat):
            zeilen.append(MaskenEintragDTO(id=z["id"], tabelle="einnahmen", datum=z["datum"], von=z["von"],
                                           betrag=Fraction(z["betrag"]), kategorie=z["kategorie"],
                                           notiz=z["kommentar"]))
    reihenfolge = dbm.eintrags_reihenfolge(db)
    return sorted(zeilen, key=lambda z: reihenfolge.get((z.tabelle, z.id), 0), reverse=True)


def uebersicht(db) -> UebersichtDTO:
    _eingerichtet_pruefen(db)
    buch = dbm.laden(db)
    letzter = dbm.letzter_abschluss(db)
    vorher = kontostaende(buch, letzter or "0000-00")
    jetzt = kontostaende(buch)
    personen = [KontoZeileDTO(p.name, vorher[p.name], jetzt[p.name],
                              "endabgerechnet" if p.endabgerechnet else
                              f"ausgezogen ({p.ausgezogen})" if p.ausgezogen else "")
                for p in buch.personen if p.endabgerechnet is None or vorher[p.name] != 0]
    try:
        revolut, kontrollfehler = kontrolle(buch), None
    except Fehler as f:
        revolut, kontrollfehler = erwarteter_revolut_stand(buch), str(f)
    # Checkliste vor dem Abschluss: was ist im offenen Monat eingetragen, was ist fällig?
    offen = dbm.offener_monat(db)
    quartalsende = offen[5:] in ("03", "06", "09", "12")
    auto_faellig = []
    for name in fahrzeug_namen(db):
        letzte_abr = dbm.letzte_autoabrechnung(db, name)
        if quartalsende and (letzte_abr is None or letzte_abr["bis"] < offen):
            auto_faellig.append(name)
    soll, ist = dbm.unterkonto_abgleich(db)
    return UebersichtDTO(
        personen=personen, letzter=letzter, topf_vorher=vorher[SPENDENTOPF], topf_jetzt=jetzt[SPENDENTOPF],
        revolut=revolut, kontrollfehler=kontrollfehler,
        anzahl={m: len(_gespeicherte(db, m, offen)) for m in MASKEN}, auto_faellig=auto_faellig,
        endabrechnung_moeglich=[p.name for p in buch.personen
                                if p.ausgezogen and not p.endabgerechnet and p.ausgezogen < offen],
        offene_haken=dbm.offene_haken(db, offen), unterkonto_diff=soll - ist)


def sicherung_erstellen(db, db_pfad: str, anlass: str = "") -> ErledigtDTO:
    pfad = dbm.sicherung_erstellen(db, sicherungsordner(db_pfad), anlass)
    return ErledigtDTO(text=f"Sicherung erstellt: {pfad}", datei=Path(pfad).name)


def monat_abschliessen(db, db_pfad: str, monat: str) -> ErledigtDTO:
    """Monat abschließen (mit allen Prüfungen in datenbank.py) und danach automatisch sichern."""
    dbm.monat_abschliessen(db, monat)
    pfad = dbm.sicherung_erstellen(db, sicherungsordner(db_pfad), f"nach-abschluss-{monat}")
    return ErledigtDTO(text=f"Monat {monat} ist abgeschlossen. Sicherung erstellt: {Path(pfad).name}",
                       datei=Path(pfad).name)


def monat_wieder_oeffnen(db, monat: str, grund: str) -> ErledigtDTO:
    dbm.monat_wieder_oeffnen(db, monat, grund)
    return ErledigtDTO(text=f"Monat {monat} ist wieder offen. Nach der Korrektur bitte erneut abschließen.")


# =============================================================================
# Eingabemasken
# =============================================================================

def maske(db, art: str, monat: str | None) -> MaskeDTO:
    _eingerichtet_pruefen(db)
    if art not in MASKEN:
        raise Fehler(f"Unbekannte Maske '{art}'.")
    monat = monat_pruefen(monat or dbm.offener_monat(db))
    eintraege = _gespeicherte(db, art, monat)
    return MaskeDTO(maske=art, monat=monat, offen=monat >= dbm.offener_monat(db), eintraege=eintraege,
                    summe=sum((z.betrag for z in eintraege), Fraction(0)),
                    stornierte=[EintragsRefDTO(t, n) for t, n in sorted(dbm.stornierte(db))])


def _belegte(zeilen: list[dict]) -> list[int]:
    return [i for i, z in enumerate(zeilen) if any(str(v or "").strip() for v in z.values())]


def eintragen(db, art: str, monat: str, zeilen: list[dict]) -> ErledigtDTO:
    """Eine Eingabetabelle speichern – ganz oder gar nicht. Leere Zeilen werden übersprungen.
    Fehler: StapelFehler mit {Zeilennummer in 'zeilen': Meldung}."""
    _eingerichtet_pruefen(db)
    monat_pruefen(monat)
    if monat < dbm.offener_monat(db):
        raise Fehler(f"Der Monat {monat} ist abgeschlossen.")
    belegt = _belegte(zeilen)
    if not belegt:
        raise Fehler("Die Tabelle ist leer.")
    personen, eintraege, fehler = alle_personen(db), [], {}
    for i in belegt:
        try:
            eintraege.append(eintrag_bauen(art, zeilen[i], monat, personen))
        except Fehler as f:
            fehler[i] = str(f)
    if fehler:
        raise StapelFehler(fehler)
    try:
        nummern = dbm.stapel_eintragen(db, eintraege)
    except StapelFehler as f:
        raise StapelFehler({belegt[i]: text for i, text in f.zeilen.items()}) from None
    return ErledigtDTO(anzahl=len(nummern))


TABELLEN_NAMEN = {"ausgaben": "Ausgabe", "spenden": "Spende/Spendenkonto", "zahlungen": "Zahlung",
                  "einnahmen": "Einnahme"}


def eintrag_aendern(db, art: str, tabelle: str, nr: int, monat: str, felder: dict) -> ErledigtDTO:
    """Einen gespeicherten Eintrag aus einer Maske ändern. Die Art darf sich dabei nicht ändern."""
    if art not in MASKEN:
        raise Fehler(f"Unbekannte Maske '{art}'.")
    neu = eintrag_bauen(art, felder, monat_pruefen(monat), alle_personen(db))
    wird = dbm.LISTE_FUER[type(neu)]
    if wird != tabelle:                                 # z. B. aus einer Zahlung würde eine Einnahme
        raise Fehler(f"Aus der {TABELLEN_NAMEN.get(tabelle, tabelle)} würde eine {TABELLEN_NAMEN[wird]}. "
                     f"Das geht beim Bearbeiten nicht – bitte löschen und neu eintragen.")
    dbm.eintrag_aendern(db, tabelle, nr, neu)
    return ErledigtDTO(text="Eintrag geändert.")


def eintrag_loeschen(db, tabelle: str, nr: int, grund: str = "") -> ErledigtDTO:
    dbm.eintrag_loeschen(db, tabelle, nr, grund)
    return ErledigtDTO(text="Eintrag gelöscht.")


# =============================================================================
# Anteile
# =============================================================================

def _anteile_personen(buch, monat):
    return [p.name for p in buch.personen if p.wohnt_im(monat) and p.endabgerechnet is None]


def anteile(db, monat: str | None) -> AnteileDTO:
    _eingerichtet_pruefen(db)
    offen = dbm.offener_monat(db)
    monat = monat_pruefen(monat or offen)
    buch = dbm.laden(db)
    kategorien = verteil_kategorien(db)
    return AnteileDTO(
        monat=monat, monate=[m for m in _monate_bis(db, naechster_monat(offen)) if m >= offen],
        personen=_anteile_personen(buch, monat), kategorien=kategorien,
        aktuell={k: {p: int(w) for p, w in gueltige_anteile(buch, k, monat).items()} for k in kategorien},
        offene_aenderungen=[AnteilAenderungDTO(a["person"], a["kategorie"], a["gueltig_ab"], a["wert"], a["davor"])
                            for a in dbm.anteile_in_offenen_monaten(db)])


def anteile_setzen(db, monat: str, werte: dict[str, str]) -> ErledigtDTO:
    """werte: {"Person|Kategorie": Text}. Fehlt ein Feld, zählt 0. Gespeichert werden nur Änderungen,
    alle zusammen – ganz oder gar nicht."""
    _eingerichtet_pruefen(db)
    monat_pruefen(monat)
    buch = dbm.laden(db)
    kategorien = verteil_kategorien(db)
    aenderungen, meldungen, felder = [], [], []
    for p in _anteile_personen(buch, monat):
        for k in kategorien:
            aktuell = gueltige_anteile(buch, k, monat)
            text = str(werte.get(f"{p}|{k}") or "").strip() or "0"
            if not text.isdigit() or not 0 <= int(text) <= 100:
                meldungen.append(f"{p} / {k}: '{text}' ist keine Zahl von 0 bis 100.")
                felder.append(f"{p}|{k}")
            elif int(text) != aktuell.get(p, 0):
                aenderungen.append((p, k, int(text)))
    if meldungen:
        raise FehlerMitFeldern(meldungen, felder)
    dbm.anteile_setzen(db, aenderungen, monat)
    return ErledigtDTO(text=f"{len(aenderungen)} Anteil(e) ab {monat} geändert.", anzahl=len(aenderungen))


def anteil_zuruecknehmen(db, person: str, kategorie: str, gueltig_ab: str) -> ErledigtDTO:
    dbm.anteil_loeschen(db, person, kategorie, gueltig_ab)
    return ErledigtDTO(text=f"Anteil {person} / {kategorie} ab {gueltig_ab} zurückgenommen – es gilt wieder "
                            f"der Wert davor.")


# =============================================================================
# Einrichtung: Startwerte, Personen anlegen, Kategorien, Fahrzeuge
# =============================================================================

def einrichtung(db, db_pfad: str) -> EinrichtungDTO:
    personen = [PersonDTO(z["name"], Fraction(z["startsaldo"]), z["eingezogen"], z["ausgezogen"], z["endabgerechnet"])
                for z in db.execute("SELECT * FROM personen ORDER BY rowid")]
    fahrzeug_kat = dbm.fahrzeug_kategorien_liste(db)
    kategorien = [KategorieDTO(z["name"], bool(z["aktiv"]), bool(z["fahrtenbuch"]), z["name"] in fahrzeug_kat)
                  for z in db.execute("SELECT * FROM kategorien WHERE name != ? ORDER BY rowid", (OHNE_KATEGORIE,))]
    spendentopf = Fraction(dbm.einstellung(db, "spendentopf_start", "0"))
    ordner = Path(sicherungsordner(db_pfad))
    sicherungen = sorted(ordner.glob("*.db"), reverse=True)[:10] if ordner.exists() else []
    return EinrichtungDTO(
        startmonat=dbm.einstellung(db, "startmonat"), spendentopf=spendentopf,
        abgeschlossen=dbm.letzter_abschluss(db) is not None, personen=personen, kategorien=kategorien,
        fahrzeuge=[_fahrzeug_dto(z, loeschbar=dbm.fahrzeug_loeschbar(db, z["name"]))
                   for z in db.execute("SELECT * FROM fahrzeuge ORDER BY rowid").fetchall()],
        unterkonto_start=dbm.unterkonto_start(db),
        start_summe=sum((p.startsaldo for p in personen), Fraction(0)) + spendentopf,
        db_pfad=db_pfad, sicherungsordner=str(ordner),
        sicherungen=[SicherungDTO(s.name, round(s.stat().st_size / 1024)) for s in sicherungen])


def _fahrzeug_dto(z, loeschbar=False) -> FahrzeugDTO:
    return FahrzeugDTO(z["name"], z["kategorie"], z["km_start"], z["halter"],
                       Fraction(z["verschleiss_pro_km"]) if z["verschleiss_pro_km"] else None, loeschbar)


def einrichten(db, startmonat: str, spendentopf: str) -> ErledigtDTO:
    dbm.einrichten(db, monat_pruefen(startmonat), euro(spendentopf or "0"))
    return ErledigtDTO(text="Startwerte gespeichert.")


def personen_anlegen(db, neu: list[tuple[str, str]]) -> ErledigtDTO:
    """neu: [(Name, Startsaldo als Text)]; Zeilen ohne Namen werden übersprungen."""
    liste = [(n.strip(), (s or "").strip()) for n, s in neu if n and n.strip()]
    if not liste:
        raise Fehler("Keine Namen eingetragen.")
    for n, _ in liste:
        name_pruefen(n)
    dbm.personen_anlegen(db, [(name, euro(saldo or "0")) for name, saldo in liste])
    return ErledigtDTO(text=f"{len(liste)} Person(en) angelegt, eingezogen ab {dbm.offener_monat(db)}. "
                            f"Bitte jetzt unter „Anteile“ ihre Anteile eintragen – ohne Anteile zahlen sie nichts.",
                       anzahl=len(liste))


def kategorien_anlegen(db, namen: list[str]) -> ErledigtDTO:
    neu = [k.strip() for k in namen if k.strip()]
    dbm.kategorien_anlegen(db, neu)
    return ErledigtDTO(text=f"{len(neu)} Kategorie(n) angelegt.", anzahl=len(neu))


def kategorie_aendern(db, name: str, aktiv: bool | None = None, fahrtenbuch: bool | None = None,
                      neuer_name: str | None = None) -> ErledigtDTO:
    if aktiv is not None:
        dbm.kategorie_aktiv_setzen(db, name, aktiv)
    if fahrtenbuch is not None:
        dbm.kategorie_fahrtenbuch_setzen(db, name, fahrtenbuch)
    if neuer_name is not None:
        neu = neuer_name.strip()
        dbm.kategorie_umbenennen(db, name, neu)
        return ErledigtDTO(text=f"Kategorie „{name}“ heißt jetzt „{neu}“ – überall, auch in früheren Monaten. "
                                f"Kontostände unverändert.")
    return ErledigtDTO()


def fahrzeug_anlegen(db, name: str, km_start: str, kategorie: str = "", halter: str = "",
                     verschleiss: str = "") -> ErledigtDTO:
    """Neues Fahrzeug. Ohne Kategorie: automatisch „Auto (Name)“."""
    name = name_pruefen(pflicht({"name": name}, "name", "Name"), "Fahrzeug")
    km = (km_start or "").strip()
    if not km.isdigit():
        raise Fehler("Bitte den km-Stand vor der ersten Fahrt als Zahl eintragen.")
    verschleiss = (verschleiss or "").strip()
    fz = Fahrzeug(name, (kategorie or "").strip() or f"Auto ({name})", int(km), halter or None,
                  euro(verschleiss, nur_cent=False) if verschleiss else None)
    dbm.fahrzeug_anlegen(db, fz)
    return ErledigtDTO(text=f"Fahrzeug {fz.name} angelegt (Kategorie „{fz.kategorie}“). "
                            f"Es steht jetzt oben unter „Auto“.")


def fahrzeug_aendern(db, name: str, neuer_name: str, km_start: str, halter: str = "",
                     verschleiss: str = "") -> ErledigtDTO:
    """Fahrzeug bearbeiten: Name, km-Stand zu Beginn, Halter, Verschleiß (Regeln in datenbank.fahrzeug_aendern)."""
    neuer_name = name_pruefen(pflicht({"name": neuer_name}, "name", "Name"), "Fahrzeug")
    km = (km_start or "").strip()
    if not km.isdigit():
        raise Fehler("Bitte den km-Stand zu Beginn als Zahl eintragen.")
    verschleiss = (verschleiss or "").strip()
    neu = Fahrzeug(neuer_name, "", int(km), (halter or "").strip() or None,
                   euro(verschleiss, nur_cent=False) if verschleiss else None)
    aenderungen = dbm.fahrzeug_aendern(db, name, neu)
    return ErledigtDTO(text=f"Fahrzeug {neuer_name} geändert: " + " · ".join(aenderungen) + ". "
                            f"Gilt ab der nächsten Abrechnung; gebuchte Abrechnungen bleiben unverändert.")


def fahrzeug_loeschen(db, name: str) -> ErledigtDTO:
    dbm.fahrzeug_entfernen(db, name)
    return ErledigtDTO(text=f"Fahrzeug {name} gelöscht.")


def unterkonto_start_setzen(db, betrag: str) -> ErledigtDTO:
    dbm.unterkonto_start_setzen(db, euro(betrag or "0"))
    return ErledigtDTO(text="Startbestand des Spenden-Unterkontos gespeichert.")


# =============================================================================
# Personen: Auszug, Endabrechnung, Korrekturen
# =============================================================================

def personen(db) -> PersonenDTO:
    _eingerichtet_pruefen(db)
    buch = dbm.laden(db)
    stand = kontostaende(buch)
    offen_ab = dbm.offener_monat(db)
    zeilen = [PersonZeileDTO(
        name=p.name, startsaldo=p.startsaldo, eingezogen=p.eingezogen, ausgezogen=p.ausgezogen,
        endabgerechnet=p.endabgerechnet, stand=stand[p.name], km=dbm.nicht_abgerechnete_km(db, p.name),
        loeschbar=not dbm.person_verwendet(db, p.name),
        endabrechnung_moeglich=p.ausgezogen is not None and p.endabgerechnet is None and p.ausgezogen < offen_ab)
        for p in buch.personen]
    plus2 = naechster_monat(naechster_monat(offen_ab))
    return PersonenDTO(personen=zeilen, offen_ab=offen_ab, auszugsmonate=bericht.monate(offen_ab, plus2),
                       einzugsmonate=bericht.monate(offen_ab, naechster_monat(plus2)),
                       vor_erstem_abschluss=dbm.letzter_abschluss(db) is None)


def person_auszug(db, name: str, monat: str) -> ErledigtDTO:
    dbm.person_auszug(db, name, monat_pruefen(monat))
    return ErledigtDTO(text=f"{name}: Auszug eingetragen. Ab {naechster_monat(monat)} zählt {name} bei keinem "
                            f"Schlüssel mehr mit. Das Konto bleibt offen bis zur Endabrechnung.")


def person_auszug_zuruecknehmen(db, name: str) -> ErledigtDTO:
    dbm.person_auszug_zuruecknehmen(db, name)
    return ErledigtDTO(text=f"{name}: Auszug zurückgenommen.")


def person_endabrechnung(db, name: str, auto_trotzdem: bool = False) -> ErledigtDTO:
    dbm.person_endabrechnung(db, name, auto_trotzdem=auto_trotzdem)
    return ErledigtDTO(text=f"{name} ist endabgerechnet, das Konto ist geschlossen.")


def person_aendern(db, name: str, neuer_name: str | None = None, startsaldo: str | None = None,
                   eingezogen: str | None = None) -> ErledigtDTO:
    if eingezogen is not None:
        dbm.person_einzug_aendern(db, name, monat_pruefen(eingezogen))
        return ErledigtDTO(text=f"{name}: eingezogen jetzt ab {eingezogen}.")
    if startsaldo is not None:
        dbm.person_startsaldo_aendern(db, name, euro(startsaldo or "0"))
        return ErledigtDTO(text=f"{name}: Startsaldo geändert.")
    if neuer_name is not None:
        neu = name_pruefen(neuer_name.strip())
        dbm.person_umbenennen(db, name, neu)
        return ErledigtDTO(text=f"{name} heißt jetzt {neu} – überall, auch in früheren Monaten. "
                                f"Kontostände unverändert.")
    raise Fehler("Nichts zu ändern angegeben.")


def person_loeschen(db, name: str) -> ErledigtDTO:
    dbm.person_loeschen(db, name)
    return ErledigtDTO(text=f"{name} gelöscht.")


# =============================================================================
# Fahrzeuge und Autoabrechnung
# =============================================================================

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


XLSX = "application/vnd.openxmlformats-officedocument.spreadsheetml.sheet"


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
    if teil not in FAHRZEUG_TEILE:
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
    for z in dbm.auto_eintraege(db, name, FAHRZEUG_TEILE[teil]):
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
    return ergebnis[::-1]                                       # neueste oben (Wunsch der WG, v1.1)


def fahrzeug_eintragen(db, name: str, teil: str, monat: str, zeilen: list[dict]) -> ErledigtDTO:
    """Eine Fahrzeug-Tabelle speichern – ganz oder gar nicht (wie die Masken)."""
    if teil not in FAHRZEUG_TEILE:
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


# =============================================================================
# Monatsbericht, Exporte, Bilder, Storno
# =============================================================================

def monatsbericht(db, monat: str | None) -> MonatsberichtDTO:
    _eingerichtet_pruefen(db)
    offen_ab = dbm.offener_monat(db)
    monat = monat_pruefen(monat or offen_ab)
    buch = dbm.laden(db)
    vorher = kontostaende(buch, bericht.vormonat(monat))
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
        alle_monate=bericht.monate(dbm.startmonat(db), offen_ab),
        details_blatt=details, personen_blaetter=personen, statistik_blatt=statistik)
    return inhalt, f"CoSpend_Monatsuebersicht_{monat}.xlsx", XLSX


def monat_pdf(db, monat: str, details: bool, personen: bool, statistik: bool,
              vollstaendig: bool) -> tuple[bytes, str, str]:
    offen_ab = dbm.offener_monat(db)
    inhalt = dokumente.monatsbericht_pdf(
        dbm.laden(db), monat_pruefen(monat), offen=monat >= offen_ab,
        alle_monate=bericht.monate(dbm.startmonat(db), offen_ab), details=details, kontoauszuege=personen,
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
                                       alle_monate=bericht.monate(dbm.startmonat(db), offen_ab))
    else:
        raise NichtGefunden(f"Unbekanntes Bild '{art}'.")
    name = {"kontostaende": "Kontostaende", "anteile": "Anteile"}[art]
    return inhalt, f"CoSpend_{name}_{monat}.png", "image/png"


def storno_vorschau(db, tabelle: str, nr: int) -> StornoVorschauDTO:
    alt, wirkung = dbm.storno_vorschau(db, tabelle, nr)
    return StornoVorschauDTO(tabelle=tabelle, nr=nr, alt={k: _text(v) for k, v in alt.items()}, wirkung=wirkung,
                             offener_monat=dbm.offener_monat(db))


def stornieren(db, tabelle: str, nr: int, grund: str) -> ErledigtDTO:
    dbm.storno_eintragen(db, tabelle, nr, grund)
    return ErledigtDTO(text=f"Storniert im Monat {dbm.offener_monat(db)}. Den richtigen Eintrag bitte jetzt "
                            f"im offenen Monat neu eintragen.")


# =============================================================================
# Statistik
# =============================================================================

def statistik(db) -> StatistikDTO:
    _eingerichtet_pruefen(db)
    offen_ab = dbm.offener_monat(db)
    alle = bericht.monate(dbm.startmonat(db), offen_ab)
    anzeige = alle[-12:]
    bezug = dbm.letzter_abschluss(db) or offen_ab          # Vergleichsmonat: zuletzt abgeschlossen
    buch = dbm.laden(db)

    def zeile(name, werte) -> StatZeileDTO:
        frueher = [werte.get(m, Fraction(0)) for m in alle if m < bezug][-6:]
        schnitt = bericht.durchschnitt(frueher)
        jetzt, vor = werte.get(bezug, Fraction(0)), werte.get(bericht.vormonat(bezug), Fraction(0))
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


# =============================================================================
# Kontobuch, Überträge, Protokoll
# =============================================================================

def kontobuch(db, konto: str, monat: str | None) -> KontobuchDTO:
    """monat None = offener Monat, "" = alle Monate."""
    _eingerichtet_pruefen(db)
    if konto not in ("haupt", "spenden", "beide"):
        konto = "haupt"
    offen_ab = dbm.offener_monat(db)
    monat = offen_ab if monat is None else monat
    if monat:
        monat_pruefen(monat)
    start, zeilen = dbm.kontobuch(db, None if konto == "beide" else konto, monat or None)
    soll, ist = dbm.unterkonto_abgleich(db)
    return KontobuchDTO(
        konto=konto, monat=monat, start=start,
        zeilen=[KontobuchZeileDTO(z["konto"], z["tabelle"], z["nr"], z["datum"].isoformat(), z["wer"], z["art"],
                                  z["betrag"], z["text"], z["saldo"], z["abgehakt"]) for z in zeilen],
        soll=soll, ist=ist, startmonat=dbm.startmonat(db), offen=not monat or monat >= offen_ab)


def haken_setzen(db, konto: str, tabelle: str, nr: int, an: bool) -> ErledigtDTO:
    dbm.haken_setzen(db, konto, tabelle, nr, an)
    return ErledigtDTO()


def uebertrag_eintragen(db, datum: str, betrag: str, richtung: str, notiz: str) -> ErledigtDTO:
    try:
        tag = date.fromisoformat((datum or "").strip())
    except ValueError:
        raise Fehler("Bitte das Datum des Übertrags (laut Kontoauszug) angeben.") from None
    wert = euro(pflicht({"betrag": betrag}, "betrag", "Betrag"))
    if wert <= 0:
        raise Fehler("Bitte den Betrag ohne Minus eintragen und die Richtung auswählen.")
    dbm.uebertrag_eintragen(db, tag, (1 if richtung != "zurueck" else -1) * wert, (notiz or "").strip())
    return ErledigtDTO(text="Übertrag eingetragen.")


def uebertrag_loeschen(db, nr: int) -> ErledigtDTO:
    dbm.uebertrag_loeschen(db, nr)
    return ErledigtDTO(text="Übertrag gelöscht.")


def protokoll(db, aktion: str = "", monat: str = "", suche: str = "", hoechstens: int = 300) -> ProtokollDTO:
    alle = list(reversed(dbm.protokoll(db)))
    zeilen = [z for z in alle
              if (not aktion or z["aktion"] == aktion)
              and (not monat or z["zeitpunkt"].startswith(monat))
              and (not suche or suche.lower() in " ".join(str(z[k] or "") for k in
                                                           ("was", "alt", "neu", "grund")).lower())]
    return ProtokollDTO(
        zeilen=[ProtokollZeileDTO(z["zeitpunkt"], z["aktion"], z["was"], protokoll_lesbar(z["alt"]),
                                  protokoll_lesbar(z["neu"]), z["grund"] or "") for z in zeilen[:hoechstens]],
        anzahl=len(zeilen), gesamt=len(alle), aktionen=sorted({z["aktion"] for z in alle}),
        monate=sorted({z["zeitpunkt"][:7] for z in alle}, reverse=True))
