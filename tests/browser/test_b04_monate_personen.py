"""B04 – Monatsabschluss, Stornieren, Wiederöffnen, Monatsansicht, Export, Anteile, Personen, Einrichtung."""

from io import BytesIO
from pathlib import Path

from openpyxl import load_workbook

from tests.browser.hilfen import abfrage, buch, grunddaten, staende
from tests.browser.test_b02_eingabetabelle import ausgabe_tippen, oeffnen
from wg_kasse import datenbank as dbm
from wg_kasse.logik import euro


def abschliessen(kasse):
    kasse.goto(kasse.url_basis + "/")
    kasse.check("input[name=revolut_verglichen]")
    kasse.click("button.haupt:has-text('abschließen')")
    return kasse.inner_text(".meldung")


def test_checkliste_vor_dem_abschluss(kasse):
    grunddaten(kasse.db_pfad)
    oeffnen(kasse)
    ausgabe_tippen(kasse, 0, "Anna", "Einkauf", "30", "Markt")
    kasse.click("text=Alle eintragen")
    kasse.goto(kasse.url_basis + "/")
    kopf = kasse.locator("table").first.locator("th").all_inner_texts()
    assert kopf[1:4] == ["Stand Start", "Veränderung", "Stand aktuell"]          # aktueller Stand ganz rechts
    assert kasse.locator("table").first.locator("tr:has-text('Anna') td").nth(3).inner_text() == "70,00 €"   # 50 + 30 ausgelegt − 10 Anteil
    liste = kasse.inner_text("table.checkliste")
    assert "Ausgaben\t1" in liste and "Geldeingänge\tnoch keine" in liste
    assert "Ich habe den Revolut-Stand verglichen: 129,50 €" in kasse.inner_text("main")
    kasse.click("button.haupt:has-text('abschließen')")                   # ohne Häkchen: Browser hält an
    assert kasse.dialoge == []
    assert dbm.offener_monat(dbm.oeffnen(kasse.db_pfad)) == "2027-01"


def test_checkliste_meldet_faellige_autoabrechnung_am_quartalsende(kasse):
    from tests.browser.hilfen import micra
    grunddaten(kasse.db_pfad)
    micra(kasse.db_pfad)
    for _ in range(2):
        abschliessen(kasse)                                                 # Januar, Februar
    kasse.goto(kasse.url_basis + "/")
    assert "Autoabrechnung fällig für Micra" in kasse.inner_text(".meldung.fehler")


def test_abschluss_mit_rueckfrage_und_sperre(kasse):
    grunddaten(kasse.db_pfad)
    oeffnen(kasse)
    ausgabe_tippen(kasse, 0, "Anna", "Einkauf", "30", "Markt")
    kasse.click("text=Alle eintragen")
    kasse.goto(kasse.url_basis + "/")
    kasse.check("input[name=revolut_verglichen]")
    kasse.ablehnen = 1
    kasse.click("button.haupt:has-text('abschließen')")
    assert "wirklich abschließen" in kasse.dialoge[-1][1]
    assert dbm.offener_monat(dbm.oeffnen(kasse.db_pfad)) == "2027-01"        # abgebrochen
    meldung = abschliessen(kasse)
    assert "Monat 2027-01 ist abgeschlossen. Sicherung erstellt" in meldung
    assert "offener Monat: 2027-02" in kasse.inner_text("nav")
    # Januar ist gesperrt: keine Eingabetabelle, Stornieren statt Löschen
    oeffnen(kasse, monat="2027-01")
    assert kasse.locator("#eingabe").count() == 0
    assert "Dieser Monat ist abgeschlossen" in kasse.inner_text("main")
    assert kasse.locator("text=Stornieren…").count() == 1
    assert kasse.locator("button:has-text('Bearbeiten')").count() == 0


def test_storno_mit_vorschau_grund_und_abbrechen(kasse):
    grunddaten(kasse.db_pfad)
    oeffnen(kasse)
    ausgabe_tippen(kasse, 0, "Anna", "Einkauf", "30", "Markt")
    kasse.click("text=Alle eintragen")
    abschliessen(kasse)
    oeffnen(kasse, monat="2027-01")
    kasse.click("text=Stornieren…")
    assert "So ändern sich die Kontostände" in kasse.inner_text("main")
    assert "-20,00 €" in kasse.inner_text("main")                           # Anna: −30 + 10
    kasse.click("text=Abbrechen")
    assert "/eintragen/ausgaben" in kasse.url and "monat=2027-01" in kasse.url
    kasse.click("text=Stornieren…")
    kasse.click("button:has-text('Stornieren')")                              # ohne Grund: Browser verhindert es
    assert abfrage(kasse.db_pfad, "SELECT * FROM stornos") == []
    kasse.fill("input[name=grund]", "doppelt eingetragen")
    kasse.click("button:has-text('Stornieren')")
    assert "Storniert im Monat 2027-02" in kasse.inner_text(".meldung.ok")
    assert "storniert" in kasse.inner_text("main")
    assert staende(kasse.db_pfad)["Anna"] == 50


def test_wieder_oeffnen_fragt_nach_grund(kasse):
    grunddaten(kasse.db_pfad)
    abschliessen(kasse)
    kasse.goto(kasse.url_basis + "/monat?m=2027-01")
    kasse.antworten = [""]                                                    # leerer Grund
    kasse.click("text=Monat wieder öffnen")
    assert kasse.dialoge[-1][0] == "prompt"
    assert dbm.offener_monat(dbm.oeffnen(kasse.db_pfad)) == "2027-02"
    kasse.antworten = ["Beleg vergessen"]
    kasse.click("text=Monat wieder öffnen")
    assert "Monat 2027-01 ist wieder offen" in kasse.inner_text(".meldung.ok")
    assert dbm.offener_monat(dbm.oeffnen(kasse.db_pfad)) == "2027-01"
    assert "Beleg vergessen" in kasse.goto(kasse.url_basis + "/protokoll").text()


def test_monatsansicht_auswahl_details_und_excel(kasse):
    grunddaten(kasse.db_pfad)
    oeffnen(kasse)
    ausgabe_tippen(kasse, 0, "Anna", "Einkauf", "30", "Markt")
    kasse.click("text=Alle eintragen")
    abschliessen(kasse)
    kasse.goto(kasse.url_basis + "/monat")
    assert "Monatsbericht 2027-02 – offen" in kasse.inner_text("h1")
    kasse.select_option("select[name=m]", "2027-01")
    kasse.wait_for_url("**m=2027-01")
    assert "Monatsbericht 2027-01 – abgeschlossen" in kasse.inner_text("h1")
    assert kasse.locator(".sprung").count() == 0                                 # Sprungleiste entfernt (Daniel)
    kopf = kasse.locator("h3:has-text('Ausgaben') + table thead").inner_text()
    assert "bezahlt von" in kopf and "Betrag" in kopf                            # Spaltenüberschriften
    assert "Ausgaben (1) – Summe 30,00 €" in kasse.inner_text("main")
    kasse.click("summary:has-text('Anna')")
    assert kasse.locator("details:has(summary:has-text('Anna')) table").is_visible()
    kasse.uncheck("input[name=statistik]")
    with kasse.expect_download() as d:
        kasse.click("text=Monatsübersicht als Excel-Datei")
    datei = d.value
    assert datei.suggested_filename == "CoSpend_Monatsuebersicht_2027-01.xlsx"
    mappe = load_workbook(BytesIO(Path(datei.path()).read_bytes()))
    assert "Statistik" not in mappe.sheetnames and "Details" in mappe.sheetnames


def test_anteile_aendern(kasse):
    grunddaten(kasse.db_pfad)
    kasse.goto(kasse.url_basis + "/anteile")
    kasse.select_option("select[name=monat]", "2027-02")
    kasse.wait_for_url("**monat=2027-02")
    kasse.fill("input[name='Ben|Einkauf']", "50")
    kasse.click("text=Änderungen speichern")
    assert "1 Anteil(e) ab 2027-02 geändert" in kasse.inner_text(".meldung.ok")
    assert "Anteile ab 2027-02" in kasse.inner_text("h1")
    assert kasse.input_value("input[name='Ben|Einkauf']") == "50"


def test_anteile_falsche_eingabe_behaelt_die_anderen_werte(kasse):
    """BEFUND 1 (behoben): nach einem Eingabefehler waren alle getippten Anteile weg."""
    grunddaten(kasse.db_pfad)
    kasse.goto(kasse.url_basis + "/anteile?monat=2027-02")
    kasse.fill("input[name='Ben|Einkauf']", "50")
    kasse.fill("input[name='Carla|Einkauf']", "abc")
    kasse.click("text=Änderungen speichern")
    assert "Carla / Einkauf: 'abc' ist keine Zahl von 0 bis 100" in kasse.inner_text(".meldung.fehler")
    assert len(buch(kasse.db_pfad).anteile) == 6                                # nichts gespeichert
    assert kasse.input_value("input[name='Ben|Einkauf']") == "50"              # Ben-Eingabe noch da
    assert kasse.input_value("input[name='Carla|Einkauf']") == "abc"           # die falsche auch (zum Korrigieren)
    kasse.fill("input[name='Carla|Einkauf']", "100")
    kasse.click("text=Änderungen speichern")
    assert "1 Anteil(e) ab 2027-02 geändert" in kasse.inner_text(".meldung.ok")
    assert "Anteile ab 2027-02" in kasse.inner_text("h1")


def bearbeiten(kasse, name):
    """Öffnet „Bearbeiten…“ in der Zeile der Person (seit v2.2 stehen dort alle Aktionen) und gibt die Zeile zurück."""
    zeile = kasse.locator(f"#personen tr:has(td b:text-is('{name}'))")
    zeile.locator("summary:has-text('Bearbeiten…')").click()
    return zeile


def auszug(kasse, name, monat):
    zeile = kasse.locator(f"#personen tr:has(td b:text-is('{name}'))")
    auszug = zeile.locator("form:has(input[name=aktion][value=auszug])")
    assert not auszug.locator("select[name=monat]").is_visible()              # erst nach Klick auf "Bearbeiten…"
    bearbeiten(kasse, name)
    auszug.locator("select[name=monat]").select_option(monat)
    zeile.locator("button:has-text('Auszug eintragen')").click()


def test_person_auszug_zuruecknehmen_endabrechnung(kasse):
    grunddaten(kasse.db_pfad)
    kasse.goto(kasse.url_basis + "/personen")
    auszug(kasse, "Carla", "2027-01")
    assert kasse.dialoge[-1] == ("confirm", "Auszug für Carla eintragen?")
    assert "Carla: Auszug eingetragen" in kasse.inner_text(".meldung.ok")
    carla = kasse.locator("#personen tr:has(td b:text-is('Carla'))")
    assert "ausgezogen, Konto offen" in carla.inner_text()
    assert "Endabrechnung nach Abschluss von 2027-01" in carla.inner_text()
    bearbeiten(kasse, "Carla").locator("button:has-text('zurücknehmen')").click()
    assert "wohnt hier" in kasse.locator("#personen tr:has(td b:text-is('Carla'))").inner_text()
    auszug(kasse, "Carla", "2027-01")
    abschliessen(kasse)
    kasse.goto(kasse.url_basis + "/personen")
    assert "Endabrechnung jetzt möglich" in carla.inner_text()
    bearbeiten(kasse, "Carla").locator("button:has-text('Endabrechnung')").click()
    assert "Carla hat noch -20,50 € offen" in kasse.inner_text(".meldung.fehler")
    db = dbm.oeffnen(kasse.db_pfad)
    from datetime import date
    from wg_kasse.logik import Zahlung
    dbm.zahlung_eintragen(db, Zahlung("Carla", date(2027, 2, 1), euro("20,50")))
    kasse.goto(kasse.url_basis + "/personen")
    bearbeiten(kasse, "Carla").locator("button:has-text('Endabrechnung')").click()
    assert "Carla ist endabgerechnet" in kasse.inner_text(".meldung.ok")


def test_startsaldo_aendern_und_person_loeschen(kasse):
    grunddaten(kasse.db_pfad)
    kasse.goto(kasse.url_basis + "/personen")
    ben = bearbeiten(kasse, "Ben")
    saldo = ben.locator("form:has(input[name=aktion][value=startsaldo])")
    saldo.locator("input[name=startsaldo]").fill("12,30")
    saldo.locator("button:has-text('ändern')").click()
    assert staende(kasse.db_pfad)["Ben"] == euro("12,30")
    # Anna: Startsaldo-Feld zeigt "50,00 €" – unverändert absenden darf nichts kaputt machen
    anna = bearbeiten(kasse, "Anna")
    anna.locator("form:has(input[name=aktion][value=startsaldo]) button:has-text('ändern')").click()
    assert staende(kasse.db_pfad)["Anna"] == 50
    bearbeiten(kasse, "Ben").locator("button:has-text('Löschen')").click()
    assert "Ben gelöscht" in kasse.inner_text(".meldung.ok")


def test_protokoll_filter_und_lesbar(kasse):
    grunddaten(kasse.db_pfad)
    oeffnen(kasse)
    ausgabe_tippen(kasse, 0, "Anna", "Einkauf", "30,50", "Markt")
    kasse.click("text=Alle eintragen")
    kasse.goto(kasse.url_basis + "/protokoll")
    kasse.select_option("select[name=aktion]", "eingetragen")
    kasse.click("text=Filtern")
    zeilen = kasse.locator("tbody tr")
    assert zeilen.count() == 1
    assert "Betrag: 30,50 €" in zeilen.inner_text() and "Ausgelegt von: Anna" in zeilen.inner_text()
    kasse.fill("input[name=suche]", "gibtsnicht")
    kasse.click("text=Filtern")
    assert "Keine Einträge" in kasse.inner_text("tbody")
    kasse.click("text=alle zeigen")
    assert kasse.locator("tbody tr").count() > 10


def test_kontobuch_abhaken_ohne_neuladen(kasse):
    from datetime import date
    from wg_kasse.logik import Spende, Zahlung
    grunddaten(kasse.db_pfad)
    db = dbm.oeffnen(kasse.db_pfad)
    dbm.stapel_eintragen(db, [Zahlung("Ben", date(2027, 1, 3), euro("63")), Spende(date(2027, 1, 5), euro("20"))])
    kasse.goto(kasse.url_basis + "/kontobuch")
    assert kasse.inner_text(".reiter b") == "Hauptkonto"
    assert "0 von 2 abgehakt" in kasse.inner_text("#fortschritt")
    zeilen = kasse.locator("#kontobuch tbody tr:has(input.haken)")
    zeilen.nth(0).locator("input.haken").check()
    kasse.wait_for_function("document.getElementById('anzahl-abgehakt').textContent === '1'")
    assert abfrage(kasse.db_pfad, "SELECT tabelle FROM kontobuch_haken") == [{"tabelle": "zahlungen"}]
    kasse.check("#nuroffene")                                          # abgehakte ausblenden
    assert not zeilen.nth(0).is_visible() and zeilen.nth(1).is_visible()
    kasse.reload()                                                     # Haken ist gespeichert
    assert "1 von 2 abgehakt" in kasse.inner_text("#fortschritt")
    # Spenden-Unterkonto: Übertrag eintragen, danach passt der Abgleich
    kasse.click(".reiter >> text=Spenden-Unterkonto")
    assert "Noch 20,00 € vom Hauptkonto aufs Spenden-Unterkonto" in kasse.inner_text("#unterkonto")
    kasse.fill("input[name=datum]", "2027-01-06")
    kasse.fill("input[name=betrag]", "20")
    kasse.click("text=Übertrag eintragen")
    assert "Übertrag eingetragen" in kasse.inner_text(".meldung.ok")
    assert "Passt." in kasse.inner_text("#unterkonto")
    assert kasse.inner_text(".reiter b") == "Spenden-Unterkonto"       # bleibt auf dem Reiter


def test_person_umbenennen_im_browser(kasse):
    grunddaten(kasse.db_pfad)
    kasse.goto(kasse.url_basis + "/personen")
    zeile = bearbeiten(kasse, "Ben")
    zeile.locator("input[name=neuer_name]").fill("Benno")
    zeile.locator("button:has-text('umbenennen')").click()
    assert "Ben heißt jetzt Benno" in kasse.inner_text(".meldung.ok")
    assert any("umbenennen?" in d[1] for d in kasse.dialoge)                # Rückfrage vorher
    assert kasse.locator("td b:text-is('Benno')").count() == 1 and kasse.locator("td b:text-is('Ben')").count() == 0


def test_zum_teilen_bilder_und_pdf_herunterladen(kasse):
    grunddaten(kasse.db_pfad)
    kasse.goto(kasse.url_basis + "/")
    kasse.click("nav >> text=Berichte")                                 # seit v2.2 unter „Berichte“
    kasse.click("nav.unter >> text=Zum Teilen")
    for bild in ("#bild-kontostaende", "#bild-anteile"):                # Bilder im Browser wirklich geladen
        kasse.wait_for_function(f"document.querySelector('{bild}').naturalWidth > 0")
    assert "vorläufig" in kasse.inner_text("main")                      # noch kein Monat abgeschlossen
    with kasse.expect_download() as d:
        kasse.locator("section:has(#bild-kontostaende) >> text=Als Bild speichern").click()
    assert d.value.suggested_filename == "CoSpend_Kontostaende_2027-01.png"
    kasse.goto(kasse.url_basis + "/monat")
    with kasse.expect_download() as d:
        kasse.click("text=… als PDF")
    assert d.value.suggested_filename == "CoSpend_Monatsbericht_2027-01.pdf"
    assert open(d.value.path(), "rb").read(4) == b"%PDF"


def test_backup_und_kategorie_inaktiv(kasse):
    grunddaten(kasse.db_pfad)
    kasse.goto(kasse.url_basis + "/")
    kasse.click("nav >> text=Backup")
    kasse.click("text=Sicherung jetzt erstellen")
    assert "Sicherung erstellt" in kasse.inner_text(".meldung.ok")
    assert kasse.inner_text("nav a.aktiv") == "Backup"                      # bleibt auf der Backup-Seite
    assert list((Path(kasse.db_pfad).parent / "sicherungen").glob("*.db"))
    kasse.goto(kasse.url_basis + "/anteile")                               # Kategorien: unten unter Anteile
    kategorien = kasse.locator("#kategorien")
    assert not kategorien.locator("textarea").is_visible()                 # zugeklappt
    kasse.click("#kategorien > summary")
    kategorien.locator("tr:has(td:text-is('Einkauf'))").locator("text=inaktiv setzen").click()
    assert "inaktiv" in kasse.locator("#kategorien tr:has(td:text-is('Einkauf'))").inner_text()   # wieder offen
    oeffnen(kasse)
    optionen = kasse.locator("#eingabe tbody tr").nth(0).locator("select[name=kategorie] option").all_inner_texts()
    assert "Einkauf" not in optionen
