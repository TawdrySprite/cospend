"""B01 – Grundlagen: Kasse von null über die Oberfläche einrichten, Menü, alle Seiten öffnen ohne Fehler.
Seit v2.2 gibt es keine Einrichtung mehr: Startwerte + Personen unter Personen, Kategorien unter Anteile,
Fahrzeuge unter Auto („+ Neues Fahrzeug“), Datensicherung unter Backup."""

from tests.browser.hilfen import abfrage, buch, grunddaten

# Menügruppen (obere Leiste) und ihre Seiten (zweite Leiste, nur bei mehr als einer Seite)
MENUE = {"Aktueller Monat": [],
         "Eintragen": ["Ausgaben", "Geldeingänge", "Spendeneinnahmen", "Spendenausgaben"],
         "Auto": ["Gemeinsame Abrechnung", "+ Neues Fahrzeug"],
         "Personen & Anteile": ["Personen", "Anteile"],
         "Kontobuch": [],
         "Berichte": ["Monatsberichte", "Zum Teilen", "Statistik", "Protokoll"],
         "Backup": []}


def test_kasse_von_null_ueber_die_oberflaeche(kasse):
    kasse.goto(kasse.url_basis + "/")
    assert "Personen" in kasse.title()                          # ohne Startmonat: Personen mit den Startwerten
    assert "Zuerst: Startwerte" in kasse.inner_text("main")
    kasse.fill("input[name=startmonat]", "2027-01")
    kasse.fill("input[name=spendentopf]", "100")
    kasse.click("text=Speichern")
    assert kasse.locator(".meldung.ok").inner_text().startswith("Startwerte gespeichert")

    # Personen: immer in der letzten Tabellenzeile, eine nach der anderen
    for n, s in [("Anna", "50"), ("Ben", ""), ("Carla", "-20,50")]:
        kasse.fill("tr.neu input[name=name]", n)
        kasse.fill("tr.neu input[name=startsaldo]", s)
        kasse.press("tr.neu input[name=startsaldo]", "Enter")             # Enter schickt die Zeile ab
        assert "1 Person(en) angelegt" in kasse.locator(".meldung.ok").inner_text()
    assert kasse.locator("#personen tbody tr:not(.neu)").count() == 3
    kasse.click("text=Kontrolle Startbestand…")
    assert "Summe aller Startsalden + Spendentopf = 129,50 €" in kasse.inner_text("main")

    # Kategorien: unten auf der Seite Anteile (ohne Kategorien schon aufgeklappt)
    kasse.click("nav.unter >> text=Anteile")
    kasse.fill("textarea[name=kategorien]", "Einkauf\nHausprojekt")
    kasse.click("text=Kategorien anlegen")
    assert "2 Kategorie(n) angelegt" in kasse.inner_text(".meldung.ok")
    for p in ["Anna", "Ben", "Carla"]:
        kasse.fill(f"input[name='{p}|Einkauf']", "100")
    kasse.fill("input[name='Carla|Hausprojekt']", "50")
    kasse.click("text=Änderungen speichern")
    assert "4 Anteil(e) ab 2027-01 geändert" in kasse.inner_text("main")
    b = buch(kasse.db_pfad)
    assert [p.name for p in b.personen] == ["Anna", "Ben", "Carla"] and len(b.anteile) == 4
    assert b.personen[2].startsaldo == -20.5


def test_jeder_menuepunkt_oeffnet_eine_seite_und_ist_markiert(kasse):
    grunddaten(kasse.db_pfad)
    kasse.goto(kasse.url_basis + "/")
    assert kasse.locator("nav:not(.unter) a").all_inner_texts() == list(MENUE)
    for gruppe, seiten in MENUE.items():
        kasse.click(f"nav:not(.unter) >> text='{gruppe}'")
        assert kasse.inner_text("nav:not(.unter) a.aktiv") == gruppe              # Gruppe hervorgehoben
        assert kasse.locator("h1").count() == 1, gruppe
        if not seiten:
            assert kasse.locator("nav.unter").count() == 0
        if seiten:                                                                 # Reihenfolge wie gewünscht
            assert kasse.locator("nav.unter a").all_inner_texts() == seiten
        for s in seiten:
            kasse.click(f"nav.unter >> text='{s}'")
            assert kasse.inner_text("nav.unter a.aktiv") == s, s                  # Seite hervorgehoben
            assert kasse.inner_text("nav:not(.unter) a.aktiv") == gruppe, s
            assert kasse.locator("h1").count() == 1, s
    assert "offener Monat: 2027-01" in kasse.inner_text("nav")


def test_fahrzeugseite_gehoert_zur_gruppe_auto(kasse):
    from tests.browser.hilfen import micra
    grunddaten(kasse.db_pfad)
    micra(kasse.db_pfad)
    kasse.goto(kasse.url_basis + "/")
    kasse.click("nav:not(.unter) >> text='Auto'")                     # Auto öffnet das erste Fahrzeug
    assert kasse.inner_text("h1") == "Micra"
    assert kasse.inner_text("nav:not(.unter) a.aktiv") == "Auto"
    assert kasse.locator("nav.unter a").all_inner_texts() == ["Micra", "Gemeinsame Abrechnung", "+ Neues Fahrzeug"]
    assert kasse.inner_text("nav.unter a.aktiv") == "Micra"
    kasse.click("nav.unter >> text='Gemeinsame Abrechnung'")
    assert "Gemeinsame Abrechnung" in kasse.inner_text("h1")


def test_neues_fahrzeug_ueber_das_plus(kasse):
    grunddaten(kasse.db_pfad)
    kasse.goto(kasse.url_basis + "/auto")
    kasse.click("nav.unter >> text='+ Neues Fahrzeug'")
    kasse.fill("input[name=name]", "Bus")
    kasse.fill("input[name=km_start]", "5000")
    kasse.select_option("select[name=halter]", "Anna")
    kasse.click("text=Fahrzeug anlegen")
    assert "Fahrzeug Bus angelegt (Kategorie „Auto (Bus)“)" in kasse.inner_text(".meldung.ok")
    assert kasse.inner_text("h1") == "Bus"                              # gleich auf der Fahrzeugseite
    assert kasse.locator("nav.unter a").all_inner_texts() == ["Bus", "Gemeinsame Abrechnung", "+ Neues Fahrzeug"]


def test_fahrzeug_bearbeiten_im_browser(kasse):
    from tests.browser.hilfen import micra
    grunddaten(kasse.db_pfad)
    micra(kasse.db_pfad)
    kasse.goto(kasse.url_basis + "/auto/Micra")
    assert not kasse.locator("#fahrzeugbearbeiten input[name=neuer_name]").is_visible()   # zugeklappt
    kasse.click("#fahrzeugbearbeiten summary")
    kasse.fill("#fahrzeugbearbeiten input[name=neuer_name]", "Flitzer")
    kasse.select_option("#fahrzeugbearbeiten select[name=halter]", "Ben")
    kasse.fill("#fahrzeugbearbeiten input[name=verschleiss]", "0,04")
    kasse.click("text=Änderungen speichern")
    assert kasse.dialoge and "Änderungen an Micra speichern?" in kasse.dialoge[-1][1]
    meldung = kasse.inner_text(".meldung.ok")
    assert "Name Micra → Flitzer" in meldung and "Kategorie Auto (Micra) → Auto (Flitzer)" in meldung
    assert kasse.inner_text("h1") == "Flitzer"
    assert "Halter Ben" in kasse.inner_text("main") and "Verschleiß 0,04 €/km" in kasse.inner_text("main")
    assert abfrage(kasse.db_pfad, "SELECT name, kategorie, halter FROM fahrzeuge") == \
        [{"name": "Flitzer", "kategorie": "Auto (Flitzer)", "halter": "Ben"}]
    # Löschen (noch keine Einträge) – ebenfalls unter Bearbeiten
    kasse.click("#fahrzeugbearbeiten summary")
    kasse.click("#fahrzeugbearbeiten button.gefahr")
    assert "Fahrzeug Flitzer gelöscht" in kasse.inner_text(".meldung.ok")
    assert abfrage(kasse.db_pfad, "SELECT name FROM fahrzeuge") == []


def test_person_bearbeiten_klappt_alle_punkte_auf(kasse):
    grunddaten(kasse.db_pfad)
    kasse.goto(kasse.url_basis + "/personen")
    zeile = kasse.locator("#personen tbody tr", has_text="Carla").first
    assert not zeile.locator("input[name=neuer_name]").is_visible()
    zeile.locator("summary", has_text="Bearbeiten…").click()
    texte = zeile.locator("details.bearbeiten").inner_text()
    for punkt in ("Umbenennen:", "Einzugsmonat:", "Startsaldo:", "Auszug:", "Löschen"):   # Löschen ganz unten
        assert punkt in texte, punkt
    assert texte.rindex("Löschen") > texte.index("Auszug:")
    zeile.locator("text=Auszug eintragen").click()
    assert "Auszug eingetragen" in kasse.inner_text(".meldung.ok")
    zeile = kasse.locator("#personen tbody tr", has_text="Carla").first
    zeile.locator("summary", has_text="Bearbeiten…").click()
    texte = zeile.locator("details.bearbeiten").inner_text()
    assert "Auszug zurücknehmen" in texte and "Auszug:" not in texte
