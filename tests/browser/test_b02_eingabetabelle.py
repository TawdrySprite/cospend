"""B02 – Die Eingabetabelle (wie Excel): Tab, Enter, Strg+Enter, Summe, Entwurf, ganz oder gar nicht."""

from fractions import Fraction

from tests.browser.hilfen import buch, grunddaten


def zeile(kasse, i):
    return kasse.locator("#eingabe tbody tr").nth(i)


def ausgabe_tippen(kasse, i, wer, kategorie, betrag, kommentar=""):
    z = zeile(kasse, i)
    z.locator("select[name=wer]").select_option(wer)
    z.locator("select[name=kategorie]").select_option(kategorie)
    z.locator("input[name=betrag]").fill(betrag)
    z.locator("input[name=kommentar]").fill(kommentar)


def oeffnen(kasse, art="ausgaben", monat=""):
    kasse.goto(f"{kasse.url_basis}/eintragen/{art}" + (f"?monat={monat}" if monat else ""))


def test_fokus_startet_im_ersten_feld(kasse):
    grunddaten(kasse.db_pfad)
    oeffnen(kasse)
    assert kasse.evaluate("document.activeElement.name") == "wer"


def test_tab_im_letzten_feld_haengt_neue_zeile_an(kasse):
    grunddaten(kasse.db_pfad)
    oeffnen(kasse)
    anzahl = kasse.locator("#eingabe tbody tr").count()
    zeile(kasse, anzahl - 1).locator("input[name=kommentar]").focus()
    kasse.keyboard.press("Tab")
    assert kasse.locator("#eingabe tbody tr").count() == anzahl + 1
    assert kasse.evaluate("document.activeElement.name") == "wer"
    assert kasse.evaluate("document.activeElement.closest('tr').cells[0].textContent") == str(anzahl + 1)


def test_tab_reihenfolge_innerhalb_einer_zeile(kasse):
    grunddaten(kasse.db_pfad)
    oeffnen(kasse)
    reihenfolge = [kasse.evaluate("document.activeElement.name || document.activeElement.className")]
    for _ in range(3):
        kasse.keyboard.press("Tab")
        reihenfolge.append(kasse.evaluate("document.activeElement.name || document.activeElement.className"))
    assert reihenfolge == ["wer", "kategorie", "betrag", "kommentar"]


def test_unten_immer_eine_leere_zeile(kasse):
    grunddaten(kasse.db_pfad)
    oeffnen(kasse)
    assert kasse.locator("#neuezeile").count() == 0                    # kein Knopf mehr nötig
    anzahl = kasse.locator("#eingabe tbody tr").count()
    zeile(kasse, anzahl - 2).locator("input[name=betrag]").fill("5")   # vorletzte Zeile: nichts Neues
    assert kasse.locator("#eingabe tbody tr").count() == anzahl
    zeile(kasse, anzahl - 1).locator("input[name=betrag]").fill("5")   # letzte Zeile -> neue leere darunter
    assert kasse.locator("#eingabe tbody tr").count() == anzahl + 1
    zeile(kasse, anzahl).locator("select[name=wer]").select_option("Anna")
    assert kasse.locator("#eingabe tbody tr").count() == anzahl + 2


def test_summe_rechnet_beim_tippen_mit(kasse):
    grunddaten(kasse.db_pfad)
    oeffnen(kasse)
    zeile(kasse, 0).locator("input[name=betrag]").fill("12,50")
    zeile(kasse, 1).locator("input[name=betrag]").fill("1.007,5")
    assert kasse.inner_text("#summe") == "1.020,00 €"


def test_enter_speichert_nicht_versehentlich(kasse):
    grunddaten(kasse.db_pfad)
    oeffnen(kasse)
    ausgabe_tippen(kasse, 0, "Anna", "Einkauf", "30")
    zeile(kasse, 0).locator("input[name=betrag]").press("Enter")
    kasse.wait_for_timeout(300)
    assert buch(kasse.db_pfad).ausgaben == []


def test_strg_enter_speichert_alle_zeilen(kasse):
    grunddaten(kasse.db_pfad)
    oeffnen(kasse)
    ausgabe_tippen(kasse, 0, "Anna", "Einkauf", "30", "Markt")
    ausgabe_tippen(kasse, 1, "Ben", "Hausprojekt", "12,34")
    zeile(kasse, 1).locator("input[name=betrag]").press("Control+Enter")
    kasse.wait_for_selector(".meldung.ok")
    assert "2 Ausgaben gespeichert" in kasse.inner_text(".meldung.ok")
    assert [a.betrag for a in buch(kasse.db_pfad).ausgaben] == [30, Fraction(1234, 100)]
    assert "Bereits eingetragen in 2027-01 (2) – Summe 42,34 €" in kasse.inner_text("main")


def test_ganz_oder_gar_nicht_fehlerzeile_markiert_nichts_gespeichert(kasse):
    grunddaten(kasse.db_pfad)
    oeffnen(kasse)
    ausgabe_tippen(kasse, 0, "Anna", "Einkauf", "30")
    z = zeile(kasse, 1)
    z.locator("select[name=wer]").select_option("Ben")
    z.locator("input[name=betrag]").fill("10")                  # Kategorie fehlt
    kasse.click("text=Alle eintragen")
    assert "1 Zeile(n) mit Fehlern – es wurde nichts gespeichert" in kasse.inner_text(".meldung.fehler")
    assert buch(kasse.db_pfad).ausgaben == []
    assert zeile(kasse, 1).get_attribute("class") == "fehler"
    assert "Kategorie" in zeile(kasse, 1).locator(".fehlertext").inner_text()
    # die Eingaben stehen noch da, und der Fokus steht in der Fehlerzeile
    assert zeile(kasse, 0).locator("input[name=betrag]").input_value() == "30"
    assert kasse.evaluate("document.activeElement.closest('tr').className") == "fehler"
    # korrigieren und erneut speichern
    zeile(kasse, 1).locator("select[name=kategorie]").select_option("Einkauf")
    kasse.click("text=Alle eintragen")
    assert "2 Ausgaben gespeichert" in kasse.inner_text(".meldung.ok")


def test_fehlerseite_verlassen_entwurf_bleibt(kasse):
    grunddaten(kasse.db_pfad)
    oeffnen(kasse)
    zeile(kasse, 0).locator("input[name=betrag]").fill("30")        # ohne Wer und Kategorie
    kasse.click("text=Alle eintragen")
    kasse.click("nav >> text=Aktueller Monat")
    oeffnen(kasse)
    assert kasse.locator("#entwurfhinweis").is_visible()
    assert zeile(kasse, 0).locator("input[name=betrag]").input_value() == "30"


def test_entwurf_ueberlebt_neuladen_und_kann_verworfen_werden(kasse):
    grunddaten(kasse.db_pfad)
    oeffnen(kasse)
    ausgabe_tippen(kasse, 0, "Carla", "Hausprojekt", "99", "Farbe")
    kasse.reload()
    assert kasse.locator("#entwurfhinweis").is_visible()
    z = zeile(kasse, 0)
    assert z.locator("select[name=wer]").input_value() == "Carla"
    assert z.locator("select[name=kategorie]").input_value() == "Hausprojekt"
    assert z.locator("input[name=kommentar]").input_value() == "Farbe"
    assert kasse.inner_text("#summe") == "99,00 €"
    kasse.click("#entwurfverwerfen")
    assert kasse.dialoge[-1][0] == "confirm"
    assert z.locator("input[name=betrag]").input_value() == ""
    kasse.reload()
    assert not kasse.locator("#entwurfhinweis").is_visible()


def test_entwurf_verwerfen_abbrechen_behaelt_zeilen(kasse):
    grunddaten(kasse.db_pfad)
    oeffnen(kasse)
    ausgabe_tippen(kasse, 0, "Carla", "Hausprojekt", "99")
    kasse.reload()
    kasse.ablehnen = 1
    kasse.click("#entwurfverwerfen")
    assert zeile(kasse, 0).locator("input[name=betrag]").input_value() == "99"


def test_nach_dem_speichern_kein_alter_entwurf(kasse):
    grunddaten(kasse.db_pfad)
    oeffnen(kasse)
    ausgabe_tippen(kasse, 0, "Anna", "Einkauf", "30")
    kasse.click("text=Alle eintragen")
    kasse.wait_for_load_state("load")
    assert "gespeichert=1" not in kasse.url                   # Merkmal wurde aus der Adresse entfernt
    kasse.reload()
    assert not kasse.locator("#entwurfhinweis").is_visible()
    assert zeile(kasse, 0).locator("input[name=betrag]").input_value() == ""
    assert len(buch(kasse.db_pfad).ausgaben) == 1               # Neuladen speichert nicht doppelt


def test_entwurf_mit_vielen_zeilen(kasse):
    grunddaten(kasse.db_pfad)
    oeffnen(kasse)
    for i in range(14):                                         # füllen bis Zeile 14 – es wächst mit
        zeile(kasse, i).locator("input[name=kommentar]").fill(f"z{i}")
    zeile(kasse, 13).locator("input[name=betrag]").fill("13")
    kasse.reload()
    # Leere Zeilen davor gehen beim Entwurf verloren – die Zeile rückt nach oben, der Wert bleibt
    werte = kasse.eval_on_selector_all("#eingabe input[name=betrag]", "e => e.map(x => x.value)")
    assert "13" in werte


def test_entwurf_je_monat_getrennt(kasse):
    grunddaten(kasse.db_pfad)
    oeffnen(kasse, monat="2027-01")
    zeile(kasse, 0).locator("input[name=betrag]").fill("11")
    kasse.select_option("select[name=monat]", "2027-02")
    kasse.wait_for_url("**monat=2027-02")
    assert zeile(kasse, 0).locator("input[name=betrag]").input_value() == ""
    zeile(kasse, 0).locator("input[name=betrag]").fill("22")
    kasse.select_option("select[name=monat]", "2027-01")
    kasse.wait_for_url("**monat=2027-01")
    assert zeile(kasse, 0).locator("input[name=betrag]").input_value() == "11"


def test_leere_tabelle_absenden(kasse):
    grunddaten(kasse.db_pfad)
    oeffnen(kasse)
    kasse.click("text=Alle eintragen")
    assert "Die Tabelle ist leer" in kasse.inner_text(".meldung.fehler")


def test_zahlungen_tag_kurzform_und_falscher_monat(kasse):
    grunddaten(kasse.db_pfad)
    oeffnen(kasse, "geldeingaenge")
    z = kasse.locator("#eingabe tbody tr")
    z.nth(0).locator("input[name=datum]").fill("3")
    z.nth(0).locator("input[name=von]").fill("Ben")
    z.nth(0).locator("input[name=betrag]").fill("63")
    z.nth(1).locator("input[name=datum]").fill("3.2.")                  # Februar, aber Monat ist Januar
    z.nth(1).locator("input[name=von]").fill("Anna")
    z.nth(1).locator("input[name=betrag]").fill("-10")                  # an Anna zurückgezahlt
    kasse.click("text=Alle eintragen")
    assert "liegt nicht im Monat 2027-01" in z.nth(1).locator(".fehlertext").inner_text()
    z.nth(1).locator("input[name=datum]").fill("31.1.")
    kasse.click("text=Alle eintragen")
    assert "2 Geldeingänge gespeichert" in kasse.inner_text(".meldung.ok")
    daten = sorted((z.datum.isoformat(), z.betrag) for z in buch(kasse.db_pfad).zahlungen)
    assert daten == [("2027-01-03", 63), ("2027-01-31", -10)]


def test_spendenausgaben_erstattet_und_spendenkonto_direkt(kasse):
    from tests.browser.hilfen import micra, staende
    grunddaten(kasse.db_pfad)
    micra(kasse.db_pfad)
    oeffnen(kasse)                                                   # Ausgaben: nur Personen
    assert "Spendenkonto (direkt)" not in zeile(kasse, 0).locator("select[name=wer] option").all_inner_texts()
    oeffnen(kasse, "spendenausgaben")
    assert kasse.inner_text("nav.unter a.aktiv") == "Spendenausgaben"
    z = zeile(kasse, 0)
    kategorien = z.locator("select[name=kategorie] option").all_inner_texts()
    assert kategorien[-1] == "Auto (Micra)"                          # seit v2.2 erlaubt, ganz unten unter „Autos“
    assert z.locator("select[name=kategorie] optgroup").get_attribute("label") == "Autos"
    assert z.locator("select[name=wer] option").all_inner_texts()[-1] == "Spendenkonto (direkt)"
    # Zeile 1: Ben hat ausgelegt und bekommt es aus den Spenden erstattet, ohne Kategorie, mit Tag
    z.locator("input[name=datum]").fill("3")
    z.locator("select[name=wer]").select_option("Ben")
    z.locator("input[name=betrag]").fill("25")
    z.locator("input[name=kommentar]").fill("Saatgut")
    # Zeile 2: direkt vom Spendenkonto, mit Kategorie und Tag
    z = zeile(kasse, 1)
    z.locator("input[name=datum]").fill("4")
    z.locator("select[name=wer]").select_option("Spendenkonto (direkt)")
    z.locator("select[name=kategorie]").select_option("Hausprojekt")
    z.locator("input[name=betrag]").fill("20")
    z.locator("input[name=kommentar]").fill("an Tafel")
    kasse.click("text=Alle eintragen")
    assert "2 Spendenausgaben gespeichert" in kasse.inner_text(".meldung.ok")
    assert "Bereits eingetragen in 2027-01 (2) – Summe 45,00 €" in kasse.inner_text("main")
    s = staende(kasse.db_pfad)
    assert s["Ben"] == 25 and s["Spendentopf"] == 55
    # Bearbeiten der direkten Auszahlung öffnet die richtige Zeile (gleiche Nummer in zwei Tabellen!)
    kasse.locator("#anzeige-spenden-1 button:has-text('Bearbeiten')").click()
    form = kasse.locator("#bearbeiten-spenden-1")
    assert form.is_visible() and form.locator("input[name=kommentar]").input_value() == "an Tafel"
    form.locator("input[name=betrag]").fill("22")
    form.locator("button:has-text('Speichern')").click()
    assert "Eintrag geändert" in kasse.inner_text(".meldung.ok")
    assert staende(kasse.db_pfad)["Spendentopf"] == 53
    # Ausgaben und Geldeingänge zeigen sie nicht; Kontobuch schon
    for maske in ("ausgaben", "geldeingaenge"):
        oeffnen(kasse, maske)
        assert "Noch nichts" in kasse.inner_text("main"), maske
    kasse.goto(kasse.url_basis + "/kontobuch?konto=spenden")         # direkt vom Spenden-Unterkonto
    assert "Auszahlung aus Spenden" in kasse.inner_text("#kontobuch")
    kasse.goto(kasse.url_basis + "/kontobuch")                         # Hauptkonto: nichts davon
    assert "Auszahlung aus Spenden" not in kasse.inner_text("#kontobuch")


def test_alte_adresse_landet_in_der_neuen_maske(kasse):
    grunddaten(kasse.db_pfad)
    oeffnen(kasse, "spenden")
    assert kasse.url.endswith("/eintragen/spendeneinnahmen")
    assert kasse.inner_text("nav.unter a.aktiv") == "Spendeneinnahmen"
    oeffnen(kasse, "zahlungen")
    assert kasse.url.endswith("/eintragen/geldeingaenge")
