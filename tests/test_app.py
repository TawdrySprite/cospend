"""
Tests für die Oberfläche: ein Test-Browser (Flask test_client) füllt die Seiten aus.
"""

from fractions import Fraction

import pytest

from wg_kasse import datenbank as dbm
from wg_kasse.app import create_app
from wg_kasse.dienste import datum_lesen
from wg_kasse.logik import Fehler, euro, kontostaende


@pytest.fixture
def client(tmp_path):
    app = create_app(tmp_path / "kasse.db")
    app.config["TESTING"] = True
    c = app.test_client()
    c.db_pfad = str(tmp_path / "kasse.db")
    return c


def einrichten(c):
    c.post("/personen", data={"aktion": "start", "startmonat": "2027-01", "spendentopf": "100"})
    c.post("/personen", data={"aktion": "personen", "name": ["Anna", "Ben", "Carla", ""],
                                 "startsaldo": ["50", "", "-20,5", ""]})
    c.post("/kategorien", data={"aktion": "kategorien", "kategorien": "Einkauf\nHausprojekt\n"})
    felder = {f"{p}|{k}": "100" for p in ["Anna", "Ben", "Carla"] for k in ["Einkauf", "Hausprojekt"]}
    c.post("/anteile", data={"monat": "2027-01", **felder})


def test_tag_eingeben():
    assert datum_lesen("3", "2027-01").isoformat() == "2027-01-03"
    assert datum_lesen("3.1.", "2027-01").isoformat() == "2027-01-03"
    assert datum_lesen("03.01.2027", "2027-01").isoformat() == "2027-01-03"
    with pytest.raises(Fehler, match="nicht im Monat"):
        datum_lesen("3.2.", "2027-01")


def test_ohne_startwerte_zu_den_personen(client):
    """Seit v2.2 gibt es keine Einrichtung mehr: ohne Startmonat landet man unter Personen bei den Startwerten."""
    assert "/personen" in client.get("/").headers["Location"]
    seite = client.get("/personen").get_data(as_text=True)
    assert "Zuerst: Startwerte" in seite and 'id="personen"' not in seite      # noch keine Personentabelle
    assert "/personen" in client.get("/einrichtung").headers["Location"]       # alte Adresse leitet weiter


def test_einrichtung_und_anteile(client):
    einrichten(client)
    db = dbm.oeffnen(client.db_pfad)
    buch = dbm.laden(db)
    assert [p.name for p in buch.personen] == ["Anna", "Ben", "Carla"]
    assert buch.personen[2].startsaldo == euro("-20,5")
    assert len(buch.anteile) == 6


def test_eingabetabelle_ganz_oder_gar_nicht(client):
    einrichten(client)
    zeilen = {"monat": "2027-01",
              "wer": ["Anna", "Ben", "", ""], "kategorie": ["Einkauf", "Einkauf", "", ""],
              "betrag": ["30", "12,5", "", ""], "kommentar": ["Markt", "", "", ""]}
    # Zeile 2 ohne Kategorie -> nichts wird gespeichert
    falsch = dict(zeilen, kategorie=["Einkauf", "", "", ""])
    seite = client.post("/eintragen/ausgaben", data=falsch).get_data(as_text=True)
    assert "Kategorie" in seite and "nichts gespeichert" in seite
    assert dbm.laden(dbm.oeffnen(client.db_pfad)).ausgaben == []
    # korrigiert -> beide gespeichert, leere Zeilen ignoriert
    antwort = client.post("/eintragen/ausgaben", data=zeilen, follow_redirects=True).get_data(as_text=True)
    assert "2 Ausgaben gespeichert" in antwort
    assert "42,50 €" in antwort                                   # Summe der gespeicherten Liste
    stand = kontostaende(dbm.laden(dbm.oeffnen(client.db_pfad)))
    assert stand["Anna"] == 50 + 30 - Fraction(85, 6)              # Start 50, +30, − 42,50/3


def test_zahlungen_mit_tag(client):
    einrichten(client)
    client.post("/eintragen/geldeingaenge", data={"monat": "2027-01", "datum": ["3"], "von": ["Ben"], "betrag": ["63"],
                                                   "spende": [""], "kategorie": [""], "notiz": ["Vorauszahlung"]})
    z = dbm.laden(dbm.oeffnen(client.db_pfad)).zahlungen[0]
    assert z.datum.isoformat() == "2027-01-03" and z.betrag == 63
    seite = client.get("/kontobuch?konto=beide").get_data(as_text=True)
    assert "192,50 €" in seite                                     # 50 − 20,50 + 100 + 63
    seite = client.get("/kontobuch").get_data(as_text=True)         # Hauptkonto, offener Monat
    assert "92,50 €" in seite and "192,50 €" not in seite           # Spendentopf (100) liegt auf dem Unterkonto


def test_uebersicht_und_abschluss(client):
    einrichten(client)
    seite = client.get("/").get_data(as_text=True)
    assert "129,50 €" in seite                                     # Revolut-Soll: 50 − 20,50 + 100
    client.post("/abschliessen", data={"monat": "2027-01"})
    assert dbm.offener_monat(dbm.oeffnen(client.db_pfad)) == "2027-02"
    from pathlib import Path
    sicherungen = list((Path(client.db_pfad).parent / "sicherungen").glob("*nach-abschluss-2027-01.db"))
    assert len(sicherungen) == 1                                       # automatische Sicherung
    seite = client.get("/eintragen/ausgaben?monat=2027-01").get_data(as_text=True)
    assert "abgeschlossen" in seite and "Alle eintragen" not in seite


def test_loeschen_mit_grund(client):
    einrichten(client)
    client.post("/eintragen/spendeneinnahmen", data={"monat": "2027-01", "datum": ["5"], "betrag": ["5"],
                                                      "spender": [""], "zweck": ["Gäste"]})
    db = dbm.oeffnen(client.db_pfad)
    nr = db.execute("SELECT id FROM spenden").fetchone()["id"]
    client.post("/loeschen", data={"tabelle": "spenden", "nr": nr, "grund": "doppelt"})
    assert dbm.laden(dbm.oeffnen(client.db_pfad)).spenden == []
    assert "doppelt" in client.get("/protokoll").get_data(as_text=True)


def test_vergangener_monat_stornieren_und_wieder_oeffnen(client):
    einrichten(client)
    client.post("/eintragen/ausgaben", data={"monat": "2027-01", "wer": ["Anna"], "kategorie": ["Einkauf"],
                                              "betrag": ["30"], "kommentar": ["Markt"]})
    client.post("/abschliessen", data={"monat": "2027-01"})
    client.post("/abschliessen", data={"monat": "2027-02"})
    seite = client.get("/monat?m=2027-01").get_data(as_text=True)
    assert "Stornieren" in seite and "Markt" in seite
    assert "Monat wieder öffnen" not in seite                       # Januar ist nicht der letzte Abschluss
    nr = dbm.oeffnen(client.db_pfad).execute("SELECT id FROM ausgaben").fetchone()["id"]
    vorschau = client.get(f"/stornieren?tabelle=ausgaben&nr={nr}").get_data(as_text=True)
    assert "So ändern sich die Kontostände" in vorschau and "-20,00 €" in vorschau       # Anna verliert 20
    client.post("/stornieren", data={"tabelle": "ausgaben", "nr": nr, "grund": "falscher Betrag"})
    db = dbm.oeffnen(client.db_pfad)
    assert kontostaende(dbm.laden(db))["Anna"] == euro("50")          # zurück auf den Startsaldo
    seite = client.get("/monat?m=2027-03").get_data(as_text=True)
    assert "falscher Betrag" in seite                                  # Storno steht im offenen Monat
    seite = client.get("/monat?m=2027-02").get_data(as_text=True)
    assert "Monat wieder öffnen" in seite
    client.post("/wieder-oeffnen", data={"monat": "2027-02", "grund": "Beleg vergessen"})
    assert dbm.offener_monat(dbm.oeffnen(client.db_pfad)) == "2027-02"


def test_statistik_zeigt_kategorien(client):
    einrichten(client)
    client.post("/eintragen/ausgaben", data={"monat": "2027-01", "wer": ["Anna", "Ben"],
                                              "kategorie": ["Einkauf", "Hausprojekt"], "betrag": ["30", "45"],
                                              "kommentar": ["", ""]})
    client.post("/abschliessen", data={"monat": "2027-01"})
    seite = client.get("/statistik").get_data(as_text=True)
    assert "Einkauf" in seite and "Hausprojekt" in seite and "75,00 €" in seite


def test_person_nach_dem_ersten_abschluss_hinzufuegen(client):
    einrichten(client)
    client.post("/abschliessen", data={"monat": "2027-01"})
    # Das Startsaldo-Feld ist jetzt gesperrt und wird vom Browser gar nicht mitgeschickt.
    seite = client.post("/personen", data={"aktion": "personen", "name": ["Dora", ""]},
                        follow_redirects=True).get_data(as_text=True)
    assert "1 Person(en) angelegt" in seite
    dora = dbm.laden(dbm.oeffnen(client.db_pfad)).personen[-1]
    assert dora.name == "Dora" and dora.eingezogen == "2027-02" and dora.startsaldo == 0


def test_bearbeiten_und_loeschen_im_offenen_monat(client):
    einrichten(client)
    client.post("/eintragen/geldeingaenge", data={"monat": "2027-01", "datum": ["3"], "von": ["Ben"], "betrag": ["630"],
                                                   "spende": [""], "kategorie": [""], "notiz": ["Vorauszahlung"]})
    db = dbm.oeffnen(client.db_pfad)
    nr = db.execute("SELECT id FROM zahlungen").fetchone()["id"]
    seite = client.get("/eintragen/geldeingaenge").get_data(as_text=True)
    assert "Bearbeiten" in seite and 'value="630"' in seite and 'value="03.01.2027"' in seite
    antwort = client.post(f"/aendern/geldeingaenge/{nr}", data={
        "monat": "2027-01", "tabelle": "zahlungen", "datum": "3", "von": "Ben", "betrag": "63", "spende": "",
        "kategorie": "", "notiz": "Vorauszahlung"}, follow_redirects=True).get_data(as_text=True)
    assert "Eintrag geändert" in antwort
    assert dbm.laden(dbm.oeffnen(client.db_pfad)).zahlungen[0].betrag == 63
    # Aus der Zahlung würde beim Bearbeiten eine Einnahme (Von wem = GmbH): abgelehnt
    antwort = client.post(f"/aendern/geldeingaenge/{nr}", data={
        "monat": "2027-01", "tabelle": "zahlungen", "datum": "3", "von": "GmbH", "betrag": "63", "spende": "",
        "kategorie": "Einkauf", "notiz": ""}, follow_redirects=True).get_data(as_text=True)
    assert "Aus der Zahlung würde eine Einnahme" in antwort
    client.post("/loeschen", data={"tabelle": "zahlungen", "nr": nr})            # ohne Grund
    assert dbm.laden(dbm.oeffnen(client.db_pfad)).zahlungen == []


def test_personen_auszug_und_endabrechnung(client):
    einrichten(client)
    client.post("/eintragen/ausgaben", data={"monat": "2027-01", "wer": ["Anna"], "kategorie": ["Einkauf"],
                                              "betrag": ["30"], "kommentar": [""]})
    client.post("/personen", data={"aktion": "auszug", "name": "Carla", "monat": "2027-01"})
    seite = client.get("/personen").get_data(as_text=True)
    assert "ausgezogen, Konto offen" in seite and "Endabrechnung nach Abschluss von 2027-01" in seite
    client.post("/abschliessen", data={"monat": "2027-01"})
    # Carla: Start −20,50, Anteil −10 -> muss 30,50 nachzahlen
    client.post("/eintragen/geldeingaenge", data={"monat": "2027-02", "datum": ["2"], "von": ["Carla"], "betrag": ["30,50"],
                                                   "spende": [""], "kategorie": [""], "notiz": ["Ausgleich"]})
    antwort = client.post("/personen", data={"aktion": "endabrechnung", "name": "Carla"},
                          follow_redirects=True).get_data(as_text=True)
    assert "endabgerechnet, das Konto ist geschlossen" in antwort
    assert dbm.laden(dbm.oeffnen(client.db_pfad)).personen[2].endabgerechnet == "2027-02"


def test_ausgaben_sind_nur_ausgaben(client):
    """Ausgaben-Maske (v2.1): nur Personen, Kategorie Pflicht – Spenden gehören in eigene Masken."""
    einrichten(client)
    antwort = client.post("/eintragen/ausgaben", data={
        "monat": "2027-01", "wer": ["Anna"], "kategorie": ["Einkauf"], "betrag": ["30"], "kommentar": ["Markt"]},
        follow_redirects=True).get_data(as_text=True)
    assert "1 Ausgaben gespeichert" in antwort
    assert kontostaende(dbm.laden(dbm.oeffnen(client.db_pfad)))["Anna"] == 50 + 30 - 10   # Anteil 10 (1:1:1)
    seite = client.post("/eintragen/ausgaben", data={
        "monat": "2027-01", "wer": ["Anna", "Spendenkonto (direkt)"], "kategorie": ["", "Einkauf"],
        "betrag": ["5", "5"], "kommentar": ["", ""]}).get_data(as_text=True)
    assert "Bitte &#39;Kategorie&#39; ausfüllen" in seite and "gehört unter Spendenausgaben" in seite
    assert "Spendenkonto (direkt)</option>" not in client.get("/eintragen/ausgaben").get_data(as_text=True)
    assert len(dbm.laden(dbm.oeffnen(client.db_pfad)).ausgaben) == 1


def test_negative_ausgabe_pfand(client):
    """Pfand zurück (v2.1): Anna bekommt 6 € Pfand für WG-Flaschen → Anna −6, jeder mit Anteil Einkauf +2."""
    einrichten(client)
    vorher = kontostaende(dbm.laden(dbm.oeffnen(client.db_pfad)))
    antwort = client.post("/eintragen/ausgaben", data={
        "monat": "2027-01", "wer": ["Anna"], "kategorie": ["Einkauf"], "betrag": ["-6"], "kommentar": ["Pfand"]},
        follow_redirects=True).get_data(as_text=True)
    assert "1 Ausgaben gespeichert" in antwort and "Pfand" in antwort
    nachher = kontostaende(dbm.laden(dbm.oeffnen(client.db_pfad)))
    assert nachher["Anna"] - vorher["Anna"] == -6 + 2          # bekommt 6, trägt davon aber auch ihren Anteil
    assert nachher["Ben"] - vorher["Ben"] == 2 and nachher["Carla"] - vorher["Carla"] == 2
    assert sum(nachher.values()) == sum(vorher.values())       # über Revolut ist nichts geflossen
    # zusammen mit einem Einkauf: 30 € Einkauf, 6 € Pfand -> wie 24 € Einkauf
    client.post("/eintragen/ausgaben", data={"monat": "2027-01", "wer": ["Anna"], "kategorie": ["Einkauf"],
                                              "betrag": ["30"], "kommentar": ["Getränke"]})
    ende = kontostaende(dbm.laden(dbm.oeffnen(client.db_pfad)))
    assert ende["Anna"] - vorher["Anna"] == 24 - 8 and ende["Ben"] - vorher["Ben"] == -8


def test_kategorie_mit_summe_null_oder_minus_stoert_keine_berichte(client):
    """Kasten 6 € und Pfand −6 € heben sich auf; Einkauf nur Pfand (Minus). Alle Berichte müssen gehen."""
    einrichten(client)
    client.post("/eintragen/ausgaben", data={"monat": "2027-01", "wer": ["Anna", "Ben", "Anna"],
                                              "kategorie": ["Hausprojekt", "Hausprojekt", "Einkauf"],
                                              "betrag": ["6", "-6", "-3,10"], "kommentar": ["Kasten", "Pfand", "Pfand"]})
    assert len(dbm.laden(dbm.oeffnen(client.db_pfad)).ausgaben) == 3
    client.post("/abschliessen", data={"monat": "2027-01"})
    for s in ["/", "/monat?m=2027-01", "/statistik", "/personen", "/teilen", "/monat/pdf?m=2027-01",
              "/monat/pdf?m=2027-01&vollstaendig=1", "/monat/export?m=2027-01&details=1&personen=1&statistik=1",
              "/teilen/kontostaende.png", "/teilen/anteile.png"]:
        assert client.get(s).status_code == 200, s


def test_spendenausgaben_erstattet_und_direkt_mit_tag(client):
    """Spendenausgaben (v2.1): Person -> erstattet aus dem Spendentopf · Spendenkonto (direkt). Tag immer Pflicht."""
    einrichten(client)                                 # Spendentopf startet mit 100
    antwort = client.post("/eintragen/spendenausgaben", data={
        "monat": "2027-01", "datum": ["4", "7"], "wer": ["Ben", "Spendenkonto (direkt)"],
        "kategorie": ["", "Hausprojekt"], "betrag": ["12", "20"],
        "kommentar": ["Blumen fürs Fest", "Überweisung Tafel"]}, follow_redirects=True).get_data(as_text=True)
    assert "2 Spendenausgaben gespeichert" in antwort
    buch = dbm.laden(dbm.oeffnen(client.db_pfad))
    stand = kontostaende(buch)
    assert stand["Ben"] == 12                                   # bekommt die 12 erstattet, zahlt keinen Anteil
    assert stand["Spendentopf"] == 100 - 12 - 20
    assert buch.ausgaben[0].datum.day == 4                      # der Tag wird gespeichert
    direkt = [s for s in buch.spenden if s.betrag < 0][0]
    assert direkt.betrag == -20 and direkt.datum.day == 7 and direkt.kategorie == "Hausprojekt"
    liste = antwort[antwort.index('id="gespeichert"'):]
    assert liste.index("Überweisung Tafel") < liste.index("Blumen fürs Fest")            # neueste oben
    assert "04.01.2027" in liste
    # ohne Tag: abgelehnt – auch wenn eine Person bezahlt hat
    seite = client.post("/eintragen/spendenausgaben", data={
        "monat": "2027-01", "datum": [""], "wer": ["Anna"], "kategorie": [""], "betrag": ["5"],
        "kommentar": [""]}).get_data(as_text=True)
    assert "Bitte &#39;Tag&#39; ausfüllen" in seite
    # die Spendenausgabe steht nicht unter Ausgaben, die normale Ausgabe nicht unter Spendenausgaben
    assert "Blumen fürs Fest" not in client.get("/eintragen/ausgaben").get_data(as_text=True)
    assert len(dbm.laden(dbm.oeffnen(client.db_pfad)).ausgaben) == 1


def test_monatsbericht_markiert_spendenausgaben(client):
    """v2.2.1: Auf der Monatsbericht-Seite stehen normale Ausgaben und Spendenausgaben (Person hat ausgelegt,
    Spendentopf erstattet) in derselben Liste. Die Spalte „Wer trägt die Kosten“ und die gelbe Zeile zeigen,
    welche welche ist – vorher sahen beide gleich aus (Daniel hielt eine Spendenausgabe für eine nicht
    gelöschte normale Ausgabe)."""
    einrichten(client)
    client.post("/eintragen/ausgaben", data={"monat": "2027-01", "wer": ["Anna"], "kategorie": ["Einkauf"],
                                             "betrag": ["-50"], "kommentar": ["Pfand"]})
    client.post("/eintragen/spendenausgaben", data={"monat": "2027-01", "datum": ["4"], "wer": ["Anna"],
                                                    "kategorie": ["Einkauf"], "betrag": ["50"],
                                                    "kommentar": ["Blumen"]})
    seite = client.get("/monat?m=2027-01").get_data(as_text=True)
    liste = seite[seite.index('id="eintraege"'):seite.index('id="kontoauszuege"')]
    assert "Wer trägt die Kosten" in liste
    zeilen = liste.split("<tr")
    pfand = next(z for z in zeilen if "Pfand" in z)
    blumen = next(z for z in zeilen if "Blumen" in z)
    assert "alle nach Anteilen" in pfand and "Spende" not in pfand and 'class="spende"' not in pfand
    assert blumen.startswith(' class="spende"') and "<b>Spende</b> – Spendentopf erstattet" in blumen
    assert "davon aus Spenden (1, gelb markiert):" in liste
    # Zahlungen/Spenden/Einnahmen bekommen keine zusätzliche Spalte
    client.post("/eintragen/geldeingaenge", data={"monat": "2027-01", "datum": ["5"], "von": ["Ben"],
                                                  "betrag": ["30"], "notiz": ["Beitrag"]})
    liste = client.get("/monat?m=2027-01").get_data(as_text=True)
    zahlungen = liste[liste.index("<h3>Zahlungen"):]
    zahlungen = zahlungen[:zahlungen.index("</table>")]
    assert "Wer trägt die Kosten" not in zahlungen and zahlungen.count("</th>") == 6


def test_aufteilung_text_fuer_autokosten():
    """Autoabrechnung (nach km) erscheint mit derselben Kurzbeschreibung wie in Excel/PDF."""
    from wg_kasse.dienste import ausgabe_aufteilung
    assert ausgabe_aufteilung("[]") == ("alle nach Anteilen", False)
    assert ausgabe_aufteilung('[{"art": "spendentopf", "prozent": "100", "betrag": null}]') == \
        ("Spende – Spendentopf erstattet", True)
    text, spende = ausgabe_aufteilung('[{"art": "gewichte", "werte": {"Anna": "10"}, "prozent": null, "betrag": "50"}]')
    assert "nach km" in text and not spende


def test_geldeingaenge_ohne_art_auswahl_und_ohne_spenden(client):
    """Geldeingänge (v2.1): Person -> Zahlung, GmbH/Verein -> Einnahme nach Kategorie. Spenden haben eine eigene Maske."""
    einrichten(client)
    antwort = client.post("/eintragen/geldeingaenge", data={
        "monat": "2027-01", "datum": ["3", "4", "6"], "von": ["ben", "GmbH", "Verein"],
        "betrag": ["40", "30", "10"], "kategorie": ["", "Einkauf", "Hausprojekt"],
        "notiz": ["Monatsbeitrag", "Erstattung", "Zuschuss"]}, follow_redirects=True).get_data(as_text=True)
    assert "3 Geldeingänge gespeichert" in antwort
    buch = dbm.laden(dbm.oeffnen(client.db_pfad))
    assert [(z.person, z.betrag) for z in buch.zahlungen] == [("Ben", 40)]          # „ben“ erkannt als Ben
    assert [(e.von, e.kategorie, e.betrag) for e in buch.einnahmen] == [("GmbH", "Einkauf", 30),
                                                                       ("Verein", "Hausprojekt", 10)]
    assert buch.spenden == []
    seite = client.get("/eintragen/geldeingaenge").get_data(as_text=True)
    assert '<option value="GmbH">' in seite and '<option value="Verein">' in seite     # Vorschläge für „Von wem“
    assert 'name="spende"' not in seite
    # Fehler: Einnahme ohne Kategorie, Zahlung mit Kategorie, niemand angegeben
    seite = client.post("/eintragen/geldeingaenge", data={
        "monat": "2027-01", "datum": ["3", "3", "3"], "von": ["Stadtwerke", "Anna", ""],
        "betrag": ["5", "5", "5"], "kategorie": ["", "Einkauf", ""], "notiz": ["", "", ""]}).get_data(as_text=True)
    assert "keine Person, also eine Einnahme" in seite and "hat keine Kategorie" in seite
    assert "Anonyme Spenden gehören unter Spendeneinnahmen" in seite
    assert len(dbm.laden(dbm.oeffnen(client.db_pfad)).zahlungen) == 1


def test_spendeneinnahmen(client):
    einrichten(client)
    antwort = client.post("/eintragen/spendeneinnahmen", data={
        "monat": "2027-01", "datum": ["5", "6"], "betrag": ["15", "10"], "spender": ["", "Verein"],
        "zweck": ["Spendendose", "Sommerfest"]}, follow_redirects=True).get_data(as_text=True)
    assert "2 Spendeneinnahmen gespeichert" in antwort
    buch = dbm.laden(dbm.oeffnen(client.db_pfad))
    assert [(s.spender, s.betrag, s.zweck) for s in buch.spenden] == [("", 15, "Spendendose"), ("Verein", 10, "Sommerfest")]
    assert kontostaende(buch)["Spendentopf"] == 100 + 25
    seite = client.post("/eintragen/spendeneinnahmen", data={
        "monat": "2027-01", "datum": ["", "3"], "betrag": ["5", "-5"], "spender": ["", ""],
        "zweck": ["", ""]}).get_data(as_text=True)
    assert "Bitte &#39;Tag&#39; ausfüllen" in seite and "immer ein Plus" in seite


def test_alte_adressen_fuehren_zur_neuen_maske(client):
    einrichten(client)
    for alt, neu in (("zahlungen", "geldeingaenge"), ("einnahmen", "geldeingaenge"), ("spenden", "spendeneinnahmen")):
        antwort = client.get(f"/eintragen/{alt}?monat=2027-01")
        assert antwort.status_code == 302 and f"/eintragen/{neu}?monat=2027-01" in antwort.headers["Location"]


def test_autoabrechnung_ueber_die_oberflaeche(client):
    einrichten(client)
    client.post("/kategorien", data={"aktion": "kategorien", "kategorien": "Auto (Micra)"})
    client.post("/neues-fahrzeug", data={"aktion": "fahrzeug", "name": "Micra", "kategorie": "Auto (Micra)", "km_start": "1000"})
    # Fahrtenbuch als Tabelle: Anna 60 km, Ben + Hausprojekt 40 km
    client.post("/auto/Micra", data={"teil": "fahrten", "eintragsmonat": "2027-01", "km_ende": ["1060", "1100", ""],
                                      "m1": ["Anna", "Ben", ""], "m2": ["", "Hausprojekt", ""],
                                      "m3": ["", "", ""], "m4": ["", "", ""]})
    # Das Auto selbst als Mitfahrer ergibt keinen Sinn und wird abgelehnt
    seite = client.post("/auto/Micra", data={"teil": "fahrten", "eintragsmonat": "2027-01", "km_ende": ["1150"],
                                              "m1": ["Auto (Micra)"], "m2": [""], "m3": [""], "m4": [""]}).get_data(as_text=True)
    assert "kann kein Mitfahrer sein" in seite
    assert "<option>Auto (Micra)</option>" not in client.get("/auto/Micra").get_data(as_text=True)
    client.post("/auto/Micra", data={"teil": "tankungen", "eintragsmonat": "2027-01", "bezahlt_von": ["Carla"],
                                      "betrag": ["100"], "kommentar": [""]})
    client.post("/auto/Micra", data={"teil": "fixkosten", "bezeichnung": ["Versicherung"], "betrag": ["120"],
                                      "bezahlt_von": ["Ben"], "gueltig_von": ["2027-01"], "gueltig_bis": ["2027-12"]})
    seite = client.get("/auto/Micra?von=2027-01&bis=2027-01").get_data(as_text=True)
    assert "Vorschau 2027-01 bis 2027-01" in seite and "100 km" in seite and "110,00 €" in seite   # 100 + 10 (1/12)
    client.post("/auto/Micra/abrechnen", data={"von": "2027-01", "bis": "2027-01"})
    stand = kontostaende(dbm.laden(dbm.oeffnen(client.db_pfad)))
    # 110 €: Anna 60 % = 66, Ben 20 % = 22, Hausprojekt 20 % = 22 -> je 7,33 auf Anna, Ben, Carla
    drittel = Fraction(22, 3)
    assert stand["Anna"] == 50 - 66 - drittel
    assert stand["Carla"] == euro("-20,5") + 100 - drittel
    assert stand["Ben"] == 10 - 22 - drittel
    # Fahrt im abgerechneten Zeitraum wird abgelehnt
    seite = client.post("/auto/Micra", data={"teil": "fahrten", "eintragsmonat": "2027-01", "km_ende": ["1200"],
                                              "m1": ["Anna"], "m2": [""], "m3": [""], "m4": [""]}).get_data(as_text=True)
    assert "bereits abgerechnet" in seite
    # Vorschlag für den nächsten Zeitraum: Februar bis Ende des Quartals (März)
    seite = client.get("/auto/Micra?teil=abrechnung").get_data(as_text=True)          # eigener Reiter
    assert 'name="von" value="2027-02"' in seite and 'name="bis" value="2027-03"' in seite
    for teil in ["fahrten", "tankungen", "fixkosten", "sonstige"]:
        assert client.get(f"/auto/Micra?teil={teil}").status_code == 200, teil
    # Export der (schon gebuchten) Abrechnung
    from io import BytesIO
    from openpyxl import load_workbook
    antwort = client.get("/auto/Micra/export?von=2027-01&bis=2027-01")
    blatt = load_workbook(BytesIO(antwort.data)).active
    werte = {blatt.cell(z, 1).value: blatt.cell(z, 2).value for z in range(1, blatt.max_row + 1)}
    assert werte["Gefahrene km"] == "100" and werte["Kosten (Tanken + Fixkosten-Anteile)"] == 110
    assert werte["Anna"] == round(float(-66 - drittel), 2)                       # Wirkung wie gebucht


def test_alle_fahrzeuge_gemeinsam_abrechnen(client):
    from io import BytesIO
    from openpyxl import load_workbook
    einrichten(client)
    client.post("/kategorien", data={"aktion": "kategorien", "kategorien": "Auto (Micra)\nAuto (Bus)"})
    client.post("/neues-fahrzeug", data={"aktion": "fahrzeug", "name": "Micra", "kategorie": "Auto (Micra)", "km_start": "1000"})
    client.post("/neues-fahrzeug", data={"aktion": "fahrzeug", "name": "Bus", "kategorie": "Auto (Bus)", "km_start": "5000"})
    for name, km, wer, betrag in (("Micra", "1100", "Anna", "30"), ("Bus", "5100", "Carla", "40")):
        client.post(f"/auto/{name}", data={"teil": "fahrten", "eintragsmonat": "2027-01", "km_ende": [km],
                                            "m1": [wer], "m2": [""], "m3": [""], "m4": [""]})
        client.post(f"/auto/{name}", data={"teil": "sonstige", "eintragsmonat": "2027-02", "bezeichnung": ["Öl"],
                                            "bezahlt_von": ["Ben"], "betrag": [betrag], "teile": [""]})
    seite = client.get("/auto").get_data(as_text=True)
    assert 'name="von" value="2027-01"' in seite and 'name="bis" value="2027-03"' in seite
    seite = client.get("/auto?von=2027-01&bis=2027-03").get_data(as_text=True)
    assert "Alle abrechnen und buchen" in seite and "70,00 €" in seite         # Ben: 30 + 40
    mappe = load_workbook(BytesIO(client.get("/auto/export?von=2027-01&bis=2027-03").data))
    assert mappe.sheetnames == ["Gesamt", "Micra", "Bus"]
    client.post("/auto/abrechnen", data={"von": "2027-01", "bis": "2027-03"})
    stand = kontostaende(dbm.laden(dbm.oeffnen(client.db_pfad)))
    assert stand["Ben"] == 70 and stand["Anna"] == 50 - 30 and stand["Carla"] == euro("-20,5") - 40


def test_monatsuebersicht_als_excel(client):
    from io import BytesIO
    from openpyxl import load_workbook
    einrichten(client)
    client.post("/eintragen/ausgaben", data={"monat": "2027-01", "wer": ["Anna"], "kategorie": ["Einkauf"],
                                              "betrag": ["30"], "teile": [""], "kommentar": ["Markt"]})
    client.post("/abschliessen", data={"monat": "2027-01"})
    antwort = client.get("/monat/export?m=2027-01&details=on&personen=on&statistik=on")
    assert antwort.status_code == 200
    mappe = load_workbook(BytesIO(antwort.data))
    assert mappe.sheetnames == ["Kontostände", "Ausgaben", "Details", "Statistik", "Anna", "Ben", "Carla"]
    staende = {mappe["Kontostände"].cell(z, 1).value: mappe["Kontostände"].cell(z, 4).value for z in range(5, 9)}   # Spalte D = aktueller Stand
    assert staende == {"Anna": 70.0, "Ben": -10.0, "Carla": -30.5, "Spendentopf": 100.0}
    nur_kurz = load_workbook(BytesIO(client.get("/monat/export?m=2027-01").data))
    assert nur_kurz.sheetnames == ["Kontostände", "Ausgaben"]


def test_alle_seiten_laden(client):
    einrichten(client)
    for pfad in ["/", "/eintragen/ausgaben", "/eintragen/geldeingaenge", "/anteile", "/kontobuch", "/protokoll", "/backup",
                 "/neues-fahrzeug", "/teilen", "/monat", "/monat?m=2027-01", "/statistik", "/personen", "/auto"]:
        assert client.get(pfad).status_code == 200, pfad
