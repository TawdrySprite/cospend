"""B03 – Spendenmasken, Geldeingänge, Bearbeiten und Löschen im offenen Monat.
(Die Haken „aus Spenden erstatten“ / „Spende“ gibt es seit v2.1 nicht mehr – dafür eigene Masken.)"""

import json
from fractions import Fraction

from tests.browser.hilfen import abfrage, buch, grunddaten, staende
from tests.browser.test_b02_eingabetabelle import ausgabe_tippen, oeffnen, zeile


def test_kein_aufteilen_mehr(kasse):
    grunddaten(kasse.db_pfad)
    oeffnen(kasse)
    assert kasse.locator("text=Aufteilen…").count() == 0 and kasse.locator("#teiledialog").count() == 0


def test_spendenausgabe_einer_person_mit_tag(kasse):
    grunddaten(kasse.db_pfad)
    oeffnen(kasse, "spendenausgaben")
    z = zeile(kasse, 0)
    z.locator("select[name=wer]").select_option("Anna")
    z.locator("input[name=betrag]").fill("10")
    kasse.click("text=Alle eintragen")                                    # ohne Tag: abgelehnt
    assert "Tag" in kasse.inner_text("#eingabe") and buch(kasse.db_pfad).ausgaben == []
    zeile(kasse, 0).locator("input[name=datum]").fill("9")                # die Zeile ist noch da
    kasse.click("text=Alle eintragen")
    assert "1 Spendenausgaben gespeichert" in kasse.inner_text(".meldung.ok")
    s = staende(kasse.db_pfad)
    assert s["Anna"] == 60 and s["Spendentopf"] == 90                      # Anna bekommt 10 erstattet
    assert "09.01.2027" in kasse.inner_text("#gespeichert")


def test_spendeneinnahme_und_entwurf(kasse):
    grunddaten(kasse.db_pfad)
    oeffnen(kasse, "spendeneinnahmen")
    z = zeile(kasse, 0)
    z.locator("input[name=datum]").fill("5")
    z.locator("input[name=betrag]").fill("abc")
    z.locator("input[name=spender]").fill("Oma Erna")
    kasse.click("text=Alle eintragen")
    assert buch(kasse.db_pfad).spenden == []
    oeffnen(kasse, "spendeneinnahmen")                                    # neu geladen: aus dem Entwurf
    assert zeile(kasse, 0).locator("input[name=spender]").input_value() == "Oma Erna"
    zeile(kasse, 0).locator("input[name=betrag]").fill("20")
    kasse.click("text=Alle eintragen")
    assert "1 Spendeneinnahmen gespeichert" in kasse.inner_text(".meldung.ok")
    assert staende(kasse.db_pfad)["Spendentopf"] == 120


def test_geldeingaenge_vorschlaege_ohne_spende(kasse):
    grunddaten(kasse.db_pfad)
    oeffnen(kasse, "geldeingaenge")
    vorschlaege = kasse.locator("#geber-liste option").evaluate_all("o => o.map(x => x.value)")
    assert vorschlaege[:5] == ["Anna", "Ben", "Carla", "GmbH", "Verein"]
    assert kasse.locator("#eingabe input.haken").count() == 0               # kein Haken „Spende“ mehr
    z = zeile(kasse, 0)
    z.locator("input[name=datum]").fill("5")
    z.locator("input[name=von]").fill("Verein")
    z.locator("select[name=kategorie]").select_option("Einkauf")
    z.locator("input[name=betrag]").fill("20")
    z = zeile(kasse, 1)
    z.locator("input[name=datum]").fill("7")
    z.locator("input[name=von]").fill("GmbH")
    z.locator("select[name=kategorie]").select_option("Hausprojekt")
    z.locator("input[name=betrag]").fill("30")
    z = zeile(kasse, 2)
    z.locator("input[name=datum]").fill("8")
    z.locator("input[name=von]").fill("Ben")
    z.locator("input[name=betrag]").fill("63")
    kasse.click("text=Alle eintragen")
    assert "3 Geldeingänge gespeichert" in kasse.inner_text(".meldung.ok")
    b = buch(kasse.db_pfad)
    assert b.spenden == [] and [e.von for e in b.einnahmen] == ["Verein", "GmbH"] and b.zahlungen[0].person == "Ben"
    erste = kasse.locator("#gespeichert tbody tr").first.inner_text()      # zuletzt eingetragen oben
    assert "Ben" in erste and "63,00" in erste


def _eine_ausgabe(kasse):
    grunddaten(kasse.db_pfad)
    oeffnen(kasse)
    ausgabe_tippen(kasse, 0, "Anna", "Einkauf", "30", "Markt")
    kasse.click("text=Alle eintragen")
    return abfrage(kasse.db_pfad, "SELECT id FROM ausgaben")[0]["id"]


def test_bearbeiten_aendern_speichern(kasse):
    nr = _eine_ausgabe(kasse)
    kasse.click("text=Bearbeiten")
    form = kasse.locator(f"#bearbeiten-ausgaben-{nr}")
    assert form.is_visible() and not kasse.locator(f"#anzeige-ausgaben-{nr}").is_visible()
    assert form.locator("input[name=betrag]").input_value() == "30"
    form.locator("input[name=betrag]").fill("45,10")
    form.locator("select[name=wer]").select_option("Ben")
    form.locator("text=Speichern").click()
    assert "Eintrag geändert" in kasse.inner_text(".meldung.ok")
    a = buch(kasse.db_pfad).ausgaben[0]
    assert a.betrag == Fraction(4510, 100) and a.ausgelegt_von == "Ben" and a.kommentar == "Markt"


def test_bearbeiten_abbrechen(kasse):
    nr = _eine_ausgabe(kasse)
    kasse.click("text=Bearbeiten")
    kasse.locator(f"#bearbeiten-ausgaben-{nr} >> text=Abbrechen").click()
    assert kasse.locator(f"#anzeige-ausgaben-{nr}").is_visible()


def test_bearbeiten_mit_fehler_aendert_nichts(kasse):
    nr = _eine_ausgabe(kasse)
    kasse.click("text=Bearbeiten")
    form = kasse.locator(f"#bearbeiten-ausgaben-{nr}")
    form.locator("input[name=betrag]").fill("abc")
    form.locator("text=Speichern").click()
    assert "Nicht geändert" in kasse.inner_text(".meldung.fehler")
    assert buch(kasse.db_pfad).ausgaben[0].betrag == 30


def test_zahlung_bearbeiten_datum(kasse):
    grunddaten(kasse.db_pfad)
    oeffnen(kasse, "geldeingaenge")
    z = zeile(kasse, 0)
    z.locator("input[name=datum]").fill("3")
    z.locator("input[name=von]").fill("Ben")
    z.locator("input[name=betrag]").fill("63")
    kasse.click("text=Alle eintragen")
    nr = abfrage(kasse.db_pfad, "SELECT id FROM zahlungen")[0]["id"]
    kasse.click("text=Bearbeiten")
    form = kasse.locator(f"#bearbeiten-zahlungen-{nr}")
    assert form.locator("input[name=datum]").input_value() == "03.01.2027"
    form.locator("input[name=datum]").fill("15")
    form.locator("text=Speichern").click()
    assert buch(kasse.db_pfad).zahlungen[0].datum.isoformat() == "2027-01-15"


def test_loeschen_fragt_nach_und_abbrechen_behaelt(kasse):
    _eine_ausgabe(kasse)
    kasse.ablehnen = 1
    kasse.click("button:has-text('Löschen')")
    assert kasse.dialoge[-1] == ("confirm", "Diesen Eintrag löschen?")
    assert len(buch(kasse.db_pfad).ausgaben) == 1
    kasse.click("button:has-text('Löschen')")
    assert "Eintrag gelöscht" in kasse.inner_text(".meldung.ok")
    assert buch(kasse.db_pfad).ausgaben == []
    assert "/eintragen/ausgaben" in kasse.url                       # bleibt auf derselben Seite
    alt = json.loads(abfrage(kasse.db_pfad, "SELECT alt FROM protokoll WHERE aktion = 'gelöscht'")[0]["alt"])
    assert alt["kommentar"] == "Markt"                              # alter Inhalt steht im Protokoll
