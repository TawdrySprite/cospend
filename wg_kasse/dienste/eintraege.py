"""
eintraege.py – Eingabemasken: gespeicherte Einträge anzeigen, neue eintragen, ändern, löschen, stornieren.
"""

from fractions import Fraction

from wg_kasse import datenbank as dbm
from wg_kasse.logik import DIREKT_VOM_KONTO, Fehler, OHNE_KATEGORIE
from wg_kasse.vertrag import EintragsRefDTO, ErledigtDTO, MaskeDTO, MaskenEintragDTO, StornoVorschauDTO
from wg_kasse.dienste.eingaben import eintrag_bauen, MASKEN, monat_pruefen, StapelFehler
from wg_kasse.dienste.hilfen import alle_personen, _belegte, _eingerichtet_pruefen, nur_aus_spendentopf, _text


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


def maske(db, art: str, monat: str | None) -> MaskeDTO:
    _eingerichtet_pruefen(db)
    if art not in MASKEN:
        raise Fehler(f"Unbekannte Maske '{art}'.")
    monat = monat_pruefen(monat or dbm.offener_monat(db))
    eintraege = _gespeicherte(db, art, monat)
    return MaskeDTO(maske=art, monat=monat, offen=monat >= dbm.offener_monat(db), eintraege=eintraege,
                    summe=sum((z.betrag for z in eintraege), Fraction(0)),
                    stornierte=[EintragsRefDTO(t, n) for t, n in sorted(dbm.stornierte(db))])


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


TABELLEN_NAMEN = {"ausgaben": "Ausgabe", "spenden": "Spende/Spendenausgabe", "zahlungen": "Zahlung",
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


def storno_vorschau(db, tabelle: str, nr: int) -> StornoVorschauDTO:
    alt, wirkung = dbm.storno_vorschau(db, tabelle, nr)
    return StornoVorschauDTO(tabelle=tabelle, nr=nr, alt={k: _text(v) for k, v in alt.items()}, wirkung=wirkung,
                             offener_monat=dbm.offener_monat(db))


def stornieren(db, tabelle: str, nr: int, grund: str) -> ErledigtDTO:
    dbm.storno_eintragen(db, tabelle, nr, grund)
    return ErledigtDTO(text=f"Storniert im Monat {dbm.offener_monat(db)}. Den richtigen Eintrag bitte jetzt "
                            f"im offenen Monat neu eintragen.")
