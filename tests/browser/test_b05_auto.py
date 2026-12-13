"""B05 – Autoabrechnung über die Oberfläche: Fahrzeug anlegen, Fahrtenbuch, Tanken, Fixkosten,
sonstige Kosten, Vorschau, Buchen, Aufheben, Excel, gemeinsame Abrechnung."""

from fractions import Fraction

import pytest

from tests.browser.hilfen import abfrage, buch, grunddaten, micra, staende
from wg_kasse import datenbank as dbm


def fahrzeugseite(kasse, teil="fahrten", name="Micra"):
    kasse.goto(f"{kasse.url_basis}/auto/{name}?teil={teil}")


def zeilen(kasse):
    return kasse.locator("#eingabe tbody tr")


def fahrten_tippen(kasse, liste, monat="2027-01"):
    """liste: [(km_ende, [mitfahrer…]), …]"""
    fahrzeugseite(kasse)
    kasse.fill("input[name=eintragsmonat]", monat)
    for i, (km, mit) in enumerate(liste):
        z = zeilen(kasse).nth(i)
        z.locator("input[name=km_ende]").fill(str(km))
        for j, m in enumerate(mit):
            z.locator(f"select[name=m{j + 1}]").select_option(m)
    kasse.click("text=Alle eintragen")
    return kasse.inner_text(".meldung")


def test_fahrzeug_anlegen_und_falsche_angaben(kasse):
    grunddaten(kasse.db_pfad)
    kasse.goto(kasse.url_basis + "/auto")
    assert "Noch kein Fahrzeug angelegt" in kasse.inner_text("main")
    kasse.click("main >> text=+ Neues Fahrzeug")                    # Link zum Anlegen
    assert kasse.inner_text("h1") == "Neues Fahrzeug"

    def ausfuellen(km="5000", halter="", verschleiss=""):
        form = kasse.locator("main form")
        form.locator("input[name=name]").fill("Bus")
        form.locator("input[name=kategorie]").fill("Auto (Micra)")
        form.locator("input[name=km_start]").fill(km)
        form.locator("select[name=halter]").select_option(halter)
        form.locator("input[name=verschleiss]").fill(verschleiss)
        form.locator("text=Fahrzeug anlegen").click()
    ausfuellen(verschleiss="0,05")                                  # Verschleiß ohne Halter
    assert "braucht einen Halter" in kasse.inner_text(".meldung.fehler")
    ausfuellen(km="5.000")                                          # Punkt im km-Stand
    assert "als Zahl" in kasse.inner_text(".meldung.fehler")
    ausfuellen(halter="Anna", verschleiss="0,05")
    assert "Fahrzeug Bus angelegt" in kasse.inner_text(".meldung.ok")
    assert kasse.inner_text("h1") == "Bus"                          # gleich auf der Fahrzeugseite
    assert "Halter Anna" in kasse.inner_text("main") and "0,05 €/km" in kasse.inner_text("main")


def test_fahrtenbuch_tabelle_monat_mitfahrer_und_km(kasse):
    grunddaten(kasse.db_pfad)
    micra(kasse.db_pfad)
    fahrzeugseite(kasse)
    assert kasse.input_value("input[name=eintragsmonat]") == "2027-01"          # offener Monat vorbelegt
    gruppen = zeilen(kasse).nth(0).locator("select[name=m1] optgroup")
    assert gruppen.nth(0).get_attribute("label") == "Personen"
    kategorien = gruppen.nth(1).locator("option").all_inner_texts()
    assert "Hausprojekt" in kategorien and "Auto (Micra)" not in kategorien      # nie das Auto selbst
    meldung = fahrten_tippen(kasse, [(1060, ["Anna"]), (1100, ["Ben", "Hausprojekt"])], "2027-02")
    assert "2 Einträge gespeichert (Fahrtenbuch)" in meldung
    assert kasse.input_value("input[name=eintragsmonat]") == "2027-02"          # Monat bleibt gewählt
    gespeichert = kasse.locator("h2:has-text('Gespeichert') + table tbody tr, h2:has-text('Gespeichert') + table tr")
    text = kasse.inner_text("main")
    assert "Ben, Hausprojekt" in text and "40" in text and "60" in text
    assert gespeichert.count() >= 2


def test_fahrt_unter_dem_start_km_stand_oder_doppelt_wird_abgelehnt(kasse):
    grunddaten(kasse.db_pfad)
    micra(kasse.db_pfad)
    fahrten_tippen(kasse, [(1060, ["Anna"])])
    meldung = fahrten_tippen(kasse, [(1100, ["Ben"]), (999, ["Carla"]), (1060, ["Ben"])])
    assert "nichts gespeichert" in meldung
    assert "nicht größer" in zeilen(kasse).nth(1).locator(".fehlertext").inner_text()
    assert "nicht größer" in zeilen(kasse).nth(2).locator(".fehlertext").inner_text()
    assert len(abfrage(kasse.db_pfad, "SELECT * FROM fahrten")) == 1


def test_fahrt_in_einem_spaeteren_monat_mit_kleinerem_km_stand_wird_abgelehnt(kasse):
    grunddaten(kasse.db_pfad)
    micra(kasse.db_pfad)
    fahrten_tippen(kasse, [(1100, ["Anna"])], "2027-01")
    meldung = fahrten_tippen(kasse, [(1050, ["Ben"])], "2027-02")
    assert "nichts gespeichert" in meldung and "(1100)" in zeilen(kasse).nth(0).locator(".fehlertext").inner_text()


def test_kleinerer_km_stand_im_selben_monat_wird_abgelehnt(kasse):
    """BEFUND 3 (behoben, Entscheidung Daniel): nicht still einsortieren, sondern sofort melden."""
    grunddaten(kasse.db_pfad)
    micra(kasse.db_pfad)
    fahrten_tippen(kasse, [(1060, ["Anna"]), (1100, ["Ben"])])
    meldung = fahrten_tippen(kasse, [(1050, ["Carla"])])                 # Tippfehler statt 1150?
    assert "nichts gespeichert" in meldung
    text = zeilen(kasse).nth(0).locator(".fehlertext").inner_text()
    assert "nicht größer als bei der letzten eingetragenen Fahrt (1100)" in text and "Fahrtenbuch" in text
    assert len(abfrage(kasse.db_pfad, "SELECT * FROM fahrten")) == 2


def test_reihenfolge_innerhalb_der_tabelle_muss_stimmen(kasse):
    grunddaten(kasse.db_pfad)
    micra(kasse.db_pfad)
    meldung = fahrten_tippen(kasse, [(1100, ["Anna"]), (1060, ["Ben"])])  # Zeilen vertauscht
    assert "nichts gespeichert" in meldung
    assert "(1100)" in zeilen(kasse).nth(1).locator(".fehlertext").inner_text()
    assert abfrage(kasse.db_pfad, "SELECT * FROM fahrten") == []


def test_fahrt_ohne_mitfahrer_und_ohne_monat(kasse):
    grunddaten(kasse.db_pfad)
    micra(kasse.db_pfad)
    meldung = fahrten_tippen(kasse, [(1060, [])])
    assert "„Für wen“ mindestens einen" in zeilen(kasse).nth(0).locator(".fehlertext").inner_text()


def test_km_anfang_wird_vorgeschlagen_und_luecke_abgelehnt(kasse):
    grunddaten(kasse.db_pfad)
    micra(kasse.db_pfad)                                               # km-Stand vor der ersten Fahrt: 1000
    fahrzeugseite(kasse)
    anfang = lambda i: zeilen(kasse).nth(i).locator(".km-anfang")
    assert zeilen(kasse).nth(0).locator("input[name=km_anfang]").count() == 0   # nicht veränderbar
    assert anfang(0).inner_text() == "1000"
    zeilen(kasse).nth(0).locator("input[name=km_ende]").fill("1060")
    assert anfang(1).inner_text() == "1060"                            # Zeile darunter: Ende der Zeile davor
    zeilen(kasse).nth(0).locator("input[name=km_ende]").fill("1070")   # korrigiert -> Anfang folgt
    assert anfang(1).inner_text() == "1070"
    zeilen(kasse).nth(0).locator("select[name=m1]").select_option("Anna")
    kasse.click("text=Alle eintragen")
    assert "1 Einträge gespeichert" in kasse.inner_text(".meldung")
    assert anfang(0).inner_text() == "1070"                            # nach dem Speichern: letzter km-Stand
    assert "1000" in kasse.inner_text("h2:has-text('Gespeichert') + table")   # Spalte km-Stand Anfang


def test_fuenf_fuer_wen_spalten_und_weitere_per_knopf(kasse):
    grunddaten(kasse.db_pfad)
    micra(kasse.db_pfad)
    db = dbm.oeffnen(kasse.db_pfad)
    for n in ("Dora", "Emil", "Fritz"):
        dbm.person_anlegen(db, n, Fraction(0))
    db.close()
    fahrzeugseite(kasse)
    kopf = kasse.locator("#eingabe thead th").all_inner_texts()
    assert [k for k in kopf if k.startswith("Für wen")] == [f"Für wen {i}" for i in range(1, 6)]
    kasse.fill("input[name=eintragsmonat]", "2027-01")
    z = zeilen(kasse).nth(0)
    z.locator("input[name=km_ende]").fill("1060")
    for j, n in enumerate(["Anna", "Ben", "Carla", "Dora", "Emil"]):
        z.locator(f"select[name=m{j + 1}]").select_option(n)
    assert "Für wen 6" not in kasse.locator("#eingabe thead th").all_inner_texts()   # wächst nicht von selbst
    assert kasse.inner_text("#eingabe thead th:last-child") == "+"                  # Knopf ganz rechts
    kasse.click("#neuespalte")
    assert kasse.locator("#neuespalte").is_enabled()                   # nur eine leere Spalte -> noch erlaubt
    kasse.click("#neuespalte")                                         # jetzt 2 leere (6 und 7)
    assert kasse.locator("#neuespalte").is_disabled()
    assert kasse.locator("#eingabe thead .spalteweg").count() == 2     # beide leer -> entfernbar
    kasse.locator("#eingabe thead th:has-text('Für wen 7') .spalteweg").click()
    kopf = kasse.locator("#eingabe thead th").all_inner_texts()
    assert not any(k.startswith("Für wen 7") for k in kopf) and kasse.locator("#neuespalte").is_enabled()
    z.locator("select[name=m6]").select_option("Fritz")
    assert kasse.locator("#eingabe thead .spalteweg").count() == 0     # belegte Spalte nicht entfernbar
    kasse.click("text=Alle eintragen")
    assert "1 Einträge gespeichert" in kasse.inner_text(".meldung")
    assert abfrage(kasse.db_pfad, "SELECT mitfahrer FROM fahrten")[0]["mitfahrer"].count('"') == 12   # 6 Namen


def test_entwurf_behaelt_belegte_zusatzspalten_und_verwirft_leere(kasse):
    grunddaten(kasse.db_pfad)
    micra(kasse.db_pfad)
    fahrzeugseite(kasse)
    z = zeilen(kasse).nth(0)
    z.locator("input[name=km_ende]").fill("1060")
    for j, n in enumerate(["Anna", "Ben", "Carla", "Hausprojekt", "Einkauf"]):
        z.locator(f"select[name=m{j + 1}]").select_option(n)
    kasse.click("#neuespalte")
    z.locator("select[name=m6]").select_option("Anna")                 # (doppelt – egal, nur Entwurf)
    kasse.click("#neuespalte")                                         # Spalte 7 bleibt leer
    kasse.reload()
    kopf = kasse.locator("#eingabe thead th").all_inner_texts()
    assert "Für wen 6" in kopf and not any(k.startswith("Für wen 7") for k in kopf)
    assert zeilen(kasse).nth(0).locator("select[name=m6]").input_value() == "Anna"


def test_tanken_fixkosten_sonstige(kasse):
    grunddaten(kasse.db_pfad)
    micra(kasse.db_pfad)
    fahrten_tippen(kasse, [(1100, ["Anna"])])
    fahrzeugseite(kasse, "tankungen")
    z = zeilen(kasse).nth(0)
    z.locator("select[name=bezahlt_von]").select_option("Carla")
    z.locator("input[name=betrag]").fill("50,20")
    kasse.click("text=Alle eintragen")
    assert "1 Einträge gespeichert (Tanken)" in kasse.inner_text(".meldung.ok")
    fahrzeugseite(kasse, "fixkosten")
    assert kasse.locator("input[name=eintragsmonat]").count() == 0             # Fixkosten: kein Monat oben
    z = zeilen(kasse).nth(0)
    z.locator("input[name=bezeichnung]").fill("Versicherung")
    z.locator("input[name=betrag]").fill("120")
    z.locator("select[name=bezahlt_von]").select_option("Ben")
    z.locator("input[name=gueltig_von]").fill("2027-01")
    z.locator("input[name=gueltig_bis]").fill("2027-12")
    kasse.click("text=Alle eintragen")
    assert "1 Einträge gespeichert" in kasse.inner_text(".meldung.ok")
    assert "120,00 €" in kasse.inner_text("main")                                # noch nicht verrechnet
    fahrzeugseite(kasse, "sonstige")
    z = zeilen(kasse).nth(0)
    z.locator("input[name=bezeichnung]").fill("Reifen")
    z.locator("select[name=bezahlt_von]").select_option("Anna")
    z.locator("input[name=betrag]").fill("400")
    assert kasse.locator("text=Aufteilen…").count() == 0                       # seit v1.1: immer nach km
    kasse.click("text=Alle eintragen")
    assert "1 Einträge gespeichert (Sonstige Kosten)" in kasse.inner_text(".meldung.ok")
    assert "Reifen" in kasse.inner_text("main")


def _micra_mit_daten(kasse):
    grunddaten(kasse.db_pfad)
    micra(kasse.db_pfad)
    fahrten_tippen(kasse, [(1060, ["Anna"]), (1100, ["Ben", "Hausprojekt"])])
    fahrzeugseite(kasse, "tankungen")
    z = zeilen(kasse).nth(0)
    z.locator("select[name=bezahlt_von]").select_option("Carla")
    z.locator("input[name=betrag]").fill("100")
    kasse.click("text=Alle eintragen")


def test_einzelabrechnung_vorschau_buchen_aufheben(kasse):
    _micra_mit_daten(kasse)
    fahrzeugseite(kasse)
    kasse.click(".reiter >> text=Abrechnung")                                    # eigener Reiter
    assert kasse.inner_text(".reiter b") == "Abrechnung"
    assert kasse.locator("#eingabe").count() == 0                                # keine Eingabetabelle hier
    assert kasse.input_value("input[name=von]") == "2027-01"
    assert kasse.input_value("input[name=bis]") == "2027-03"
    assert "Vorschau 2027-01 bis 2027-03" in kasse.inner_text("main")            # Vorschau sofort da
    kasse.fill("input[name=bis]", "2027-01")
    kasse.click("text=Vorschau berechnen")
    text = kasse.inner_text("main")
    assert "Vorschau 2027-01 bis 2027-01" in text and "Gefahren: 100 km" in text
    assert "Preis pro km: 1,0000 €" in text
    assert buch(kasse.db_pfad).ausgaben == []                                    # Vorschau bucht nichts
    kasse.ablehnen = 1
    kasse.click("text=Abrechnen und buchen")
    assert buch(kasse.db_pfad).ausgaben == []                                    # Rückfrage abgebrochen
    kasse.click("text=Abrechnen und buchen")
    assert "Micra: 2027-01 bis 2027-01 abgerechnet" in kasse.inner_text(".meldung.ok")
    s = staende(kasse.db_pfad)
    assert s["Carla"] == Fraction(-41, 2) + 100 - Fraction(20, 3)
    assert kasse.inner_text(".reiter b") == "Abrechnung"                         # bleibt auf dem Reiter
    assert "2027-01 bis 2027-01" in kasse.inner_text("main")                     # bisherige Abrechnungen
    fahrzeugseite(kasse)
    assert "abgerechnet" in kasse.inner_text("main")                             # Fahrten nicht mehr löschbar
    kasse.click(".reiter >> text=Abrechnung")
    kasse.antworten = ["Fahrt vergessen"]
    kasse.click("text=Aufheben")
    assert "letzte Abrechnung aufgehoben" in kasse.inner_text(".meldung.ok")
    assert buch(kasse.db_pfad).ausgaben == []


def test_einzelabrechnung_excel(kasse):
    _micra_mit_daten(kasse)
    kasse.goto(kasse.url_basis + "/auto/Micra?von=2027-01&bis=2027-03")
    with kasse.expect_download() as d:
        kasse.click("text=Vorschau als Excel-Datei")
    assert d.value.suggested_filename == "CoSpend_Autoabrechnung_Micra_2027-01_bis_2027-03.xlsx"


def test_vorschau_fuer_schon_abgerechneten_zeitraum_warnt_sofort(kasse):
    """BEFUND 2 (behoben): die Vorschau bot 'Abrechnen und buchen' an, das Buchen scheiterte erst danach."""
    _micra_mit_daten(kasse)
    db = dbm.oeffnen(kasse.db_pfad)
    dbm.auto_abrechnen(db, "Micra", "2027-01", "2027-03")
    kasse.goto(kasse.url_basis + "/auto/Micra?von=2027-01&bis=2027-03")
    assert "muss am 2027-04 beginnen" in kasse.inner_text(".meldung.fehler")
    assert kasse.locator("text=Abrechnen und buchen").count() == 0


def test_vorschau_mit_abgeschlossenem_buchungsmonat_sagt_was_geht(kasse):
    _micra_mit_daten(kasse)
    db = dbm.oeffnen(kasse.db_pfad)
    for m in ("2027-01", "2027-02", "2027-03"):
        dbm.monat_abschliessen(db, m)
    kasse.goto(kasse.url_basis + "/auto/Micra?teil=abrechnung")
    text = kasse.inner_text(".meldung.fehler")
    assert "2027-03 ist bereits abgeschlossen" in text and "auf 2027-04 oder später" in text
    kasse.fill("input[name=bis]", "2027-04")
    kasse.click("text=Vorschau berechnen")
    assert kasse.locator("text=Abrechnen und buchen").count() == 1


def test_fahrt_loeschen_mit_hinweis(kasse):
    _micra_mit_daten(kasse)
    fahrzeugseite(kasse)
    kasse.locator("button:has-text('Löschen')").first.click()
    assert "der nächsten Fahrt zugerechnet" in kasse.dialoge[-1][1]
    assert "Eintrag gelöscht" in kasse.inner_text(".meldung.ok")
    assert len(abfrage(kasse.db_pfad, "SELECT * FROM fahrten")) == 1


def test_gemeinsame_abrechnung_aller_fahrzeuge(kasse):
    _micra_mit_daten(kasse)
    from wg_kasse.auto import Fahrzeug, Fahrt
    from datetime import date
    db = dbm.oeffnen(kasse.db_pfad)
    dbm.kategorie_anlegen(db, "Auto (Bus)")
    dbm.fahrzeug_anlegen(db, Fahrzeug("Bus", "Auto (Bus)", 5000, "Anna", Fraction(1, 20)))
    dbm.fahrt_eintragen(db, "Bus", Fahrt(date(2027, 2, 1), 5100, ["Carla"]))
    kasse.goto(kasse.url_basis + "/auto")
    kasse.click("text=Vorschau berechnen")
    text = kasse.inner_text("main")
    assert "Vorschau 2027-01 bis 2027-03" in text and "Wirkung auf die Kontostände" in text
    kasse.click("text=Alle abrechnen und buchen")
    assert "Alle Fahrzeuge für 2027-01 bis 2027-03 abgerechnet" in kasse.inner_text(".meldung.ok")
    assert len(abfrage(kasse.db_pfad, "SELECT * FROM auto_abrechnungen")) == 2
    s = staende(kasse.db_pfad)
    # Anna: Start 50, Micra 60 km = −60, Hausprojekt-Drittel −20/3, Verschleiß Bus als Halter +5
    assert s["Anna"] == 50 - 60 - Fraction(20, 3) + 5
    assert s["Carla"] == Fraction(-41, 2) + 100 - Fraction(20, 3) - 100 * Fraction(1, 20)


def test_gemeinsame_abrechnung_mit_problem_bietet_kein_buchen_an(kasse):
    _micra_mit_daten(kasse)
    from wg_kasse.auto import Fahrzeug
    db = dbm.oeffnen(kasse.db_pfad)
    dbm.kategorie_anlegen(db, "Auto (Bus)")
    dbm.fahrzeug_anlegen(db, Fahrzeug("Bus", "Auto (Bus)", 5000))
    from wg_kasse.auto import Tankung
    from datetime import date
    from wg_kasse.logik import euro
    dbm.tankung_eintragen(db, "Bus", Tankung(date(2027, 1, 1), euro("30"), "Ben"))   # Kosten, aber keine Fahrt
    kasse.goto(kasse.url_basis + "/auto?von=2027-01&bis=2027-03")
    assert "Bus:" in kasse.inner_text(".meldung.fehler")
    assert kasse.locator("text=Alle abrechnen und buchen").count() == 0


def test_entwurf_auf_der_fahrzeugseite(kasse):
    grunddaten(kasse.db_pfad)
    micra(kasse.db_pfad)
    fahrzeugseite(kasse)
    zeilen(kasse).nth(0).locator("input[name=km_ende]").fill("1234")
    fahrzeugseite(kasse, "tankungen")
    assert zeilen(kasse).nth(0).locator("input[name=betrag]").input_value() == ""   # eigener Entwurf je Teil
    fahrzeugseite(kasse)
    assert zeilen(kasse).nth(0).locator("input[name=km_ende]").input_value() == "1234"
