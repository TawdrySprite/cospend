"""Bilder für die Gruppe (Kontostände, Anteile mit Prozent) und PDFs (Monatsbericht, Autoabrechnung).

Geprüft wird zuerst die RECHNUNG (bericht.py), dann dass Bilder und PDFs wirklich entstehen –
ohne Browser, nur mit Pillow und fpdf2."""

import re
from datetime import date
from fractions import Fraction
from io import BytesIO

import pytest
from openpyxl import load_workbook
from PIL import Image

from wg_kasse.anzeige import anteil_text, prozent_text
from wg_kasse import bericht, dokumente
from wg_kasse import datenbank as dbm
from wg_kasse.app import create_app
from wg_kasse.auto import Fahrt, Fahrzeug, Tankung
from wg_kasse.logik import SPENDENTOPF, Anteil, Ausgabe, Kassenbuch, Person, Zahlung, euro
from wg_kasse.monate import monat_lang


# ----------------------------------------------------------------------------- Rechnung: Prozent der Anteile

def zehn_personen(werte: dict[str, int] | None = None) -> Kassenbuch:
    namen = [f"P{i}" for i in range(1, 11)]
    werte = werte or {}
    return Kassenbuch(personen=[Person(n, eingezogen="2027-01") for n in namen],
                      anteile=[Anteil(n, "Einkauf", werte.get(n, 100), "2027-01") for n in namen])


def test_zehn_mal_hundert_ist_je_zehn_prozent():
    """Beispiel: 10 Leute mit je 100 Anteilen → je 10 %."""
    personen, tabelle = bericht.anteile_uebersicht(zehn_personen(), "2027-01", ["Einkauf"])
    assert len(personen) == 10
    assert all(tabelle["Einkauf"][n] == (100, 10) for n in personen)
    assert prozent_text(tabelle["Einkauf"]["P1"][1]) == "10,0 %"


def test_ungleiche_anteile_prozent_exakt():
    """Eine Person mit 50: Summe 950 → sie 50/950 = 5,26 %, alle anderen 100/950 = 10,53 %."""
    _, tabelle = bericht.anteile_uebersicht(zehn_personen({"P1": 50}), "2027-01", ["Einkauf"])
    assert tabelle["Einkauf"]["P1"] == (50, Fraction(5000, 950))
    assert tabelle["Einkauf"]["P2"] == (100, Fraction(10000, 950))
    assert sum(p for _, p in tabelle["Einkauf"].values()) == 100           # zusammen genau 100 %
    assert prozent_text(tabelle["Einkauf"]["P1"][1]) == "5,3 %"
    assert prozent_text(tabelle["Einkauf"]["P2"][1]) == "10,5 %"


def test_anteil_null_und_kategorie_ohne_anteile():
    buch = zehn_personen({"P1": 0})
    _, tabelle = bericht.anteile_uebersicht(buch, "2027-01", ["Einkauf", "Garten"])
    assert tabelle["Einkauf"]["P1"] == (0, 0) and tabelle["Einkauf"]["P2"][1] == Fraction(100, 9)
    assert all(w == (0, 0) for w in tabelle["Garten"].values())             # niemand hat Anteile: kein Absturz


def test_ausgezogene_zaehlen_bei_anteilen_nicht_mit():
    buch = zehn_personen()
    buch.personen[0].ausgezogen = "2026-12"
    personen, tabelle = bericht.anteile_uebersicht(buch, "2027-01", ["Einkauf"])
    assert "P1" not in personen and tabelle["Einkauf"]["P2"][1] == Fraction(100, 9)


# ----------------------------------------------------------------------------- Rechnung: wer steht auf dem Kontostände-Bild

def test_kontostaende_bild_zeilen():
    buch = Kassenbuch(personen=[Person("Anna", euro("10")), Person("Ben", euro("-5"), ausgezogen="2026-12"),
                                Person("Carla", Fraction(0), ausgezogen="2026-10", endabgerechnet="2026-11")])
    zeilen = bericht.teilen_kontostaende(buch, "2027-01")
    # Ben ist ausgezogen, schuldet aber noch → steht drauf; Carla ist endabgerechnet (0) → fällt weg
    assert [n for n, _ in zeilen] == ["Anna", "Ben", SPENDENTOPF]
    assert dict(zeilen)["Ben"] == -5


def test_monat_lang():
    assert monat_lang("2027-03") == "März 2027"


# ----------------------------------------------------------------------------- Bilder und PDFs entstehen wirklich

@pytest.fixture
def c(tmp_path):
    pfad = tmp_path / "kasse.db"
    db = dbm.oeffnen(pfad)
    dbm.einrichten(db, "2027-01", euro("100"))
    for n, s in (("Anna", "50"), ("Ben", "0"), ("Carla", "-20,50")):
        dbm.person_anlegen(db, n, euro(s))
    for k in ("Einkauf", "Hausprojekt", "Auto (Micra)"):
        dbm.kategorie_anlegen(db, k)
    for n in ("Anna", "Ben", "Carla"):
        dbm.anteil_setzen(db, n, "Einkauf", 100 if n != "Carla" else 50, "2027-01")
        dbm.anteil_setzen(db, n, "Hausprojekt", 100, "2027-01")
    dbm.fahrzeug_anlegen(db, Fahrzeug("Micra", "Auto (Micra)", 1000))
    dbm.stapel_eintragen(db, [Ausgabe("2027-01", euro("90"), "Anna", "Einkauf", kommentar="Großeinkauf"),
                              Zahlung("Ben", date(2027, 1, 3), euro("40"))])
    dbm.auto_stapel_eintragen(db, "Micra", [Fahrt(date(2027, 1, 1), 1100, ["Anna", "Ben"])])
    dbm.auto_stapel_eintragen(db, "Micra", [Tankung(date(2027, 1, 1), euro("30"), "Carla")])
    dbm.monat_abschliessen(db, "2027-01")
    db.close()
    client = create_app(pfad).test_client()
    client.db_pfad = pfad
    return client


def seitenzahl(pdf: bytes) -> int:
    return len(re.findall(rb"/Type\s*/Page[^s]", pdf))


def test_teilen_seite_und_bilder(c):
    s = c.get("/teilen").get_data(as_text=True)
    assert "Zum Teilen" in s and 'value="2027-01"' not in s           # Monatsauswahl als <option>
    assert "<option selected>2027-01</option>" in s                     # zuletzt abgeschlossener Monat vorbelegt
    for art in ("kontostaende", "anteile"):
        antwort = c.get(f"/teilen/{art}.png?m=2027-01")
        assert antwort.status_code == 200 and antwort.mimetype == "image/png"
        bild = Image.open(BytesIO(antwort.data))
        assert bild.width > 300 and bild.height > 300
    runter = c.get("/teilen/anteile.png?m=2027-01&download=1")
    assert "attachment" in runter.headers["Content-Disposition"] and "Anteile_2027-01.png" in runter.headers["Content-Disposition"]
    assert c.get("/teilen/unsinn.png").status_code == 404


def test_anteile_bild_ohne_fahrzeug_kategorie(c, monkeypatch):
    """Autokosten werden nach km verteilt – die Fahrzeug-Kategorie gehört nicht aufs Anteile-Bild."""
    gezeigt = []
    echt = dokumente.anteile_bild
    monkeypatch.setattr(dokumente, "anteile_bild", lambda buch, monat, k, **w: gezeigt.append(k) or echt(buch, monat, k, **w))
    assert c.get("/teilen/anteile.png?m=2027-01").status_code == 200
    assert gezeigt == [["Einkauf", "Hausprojekt"]]


def test_monatsbericht_pdf(c):
    voll = c.get("/monat/pdf?m=2027-01&details=on&personen=on&statistik=on&vollstaendig=1")
    assert voll.status_code == 200 and voll.mimetype == "application/pdf" and voll.data.startswith(b"%PDF")
    assert "Monatsbericht_vollstaendig_2027-01.pdf" in voll.headers["Content-Disposition"]
    knapp = c.get("/monat/pdf?m=2027-01").data
    # ohne Häkchen: nur Kontostände + Einträge; mit: + Details, Statistik und je Person (3) eine Seite
    assert seitenzahl(knapp) >= 1 and seitenzahl(voll.data) == seitenzahl(knapp) + 2 + 3
    assert c.get("/monat/pdf?m=2027-02").status_code == 200           # offener, leerer Monat: kein Absturz


@pytest.fixture
def mit_autoabrechnung(c):
    """Wie c, dazu im Februar: zwei Ausgaben, eine Zahlung und die Autoabrechnung Jan–Feb (gebucht im Februar)."""
    db = dbm.oeffnen(c.db_pfad)
    dbm.stapel_eintragen(db, [Ausgabe("2027-02", euro("30"), "Ben", "Einkauf", kommentar="Brot"),
                              Ausgabe("2027-02", euro("12"), "Carla", "Einkauf", kommentar="Milch"),
                              Ausgabe("2027-02", euro("60"), "Anna", "Hausprojekt", kommentar="Farbe"),
                              Zahlung("Carla", date(2027, 2, 2), euro("25"))])
    dbm.auto_stapel_eintragen(db, "Micra", [Fahrt(date(2027, 2, 1), 1200, ["Carla", "Hausprojekt"])])
    dbm.auto_abrechnen(db, "Micra", "2027-01", "2027-02")
    db.close()
    return c


def test_kontoauszug_kurz_summe_gleich_vollem_kontoauszug(mit_autoabrechnung):
    """Die Zusammenfassung darf nichts verschlucken: Summe je Person exakt wie alle Einzelbuchungen."""
    buch = dbm.laden(dbm.oeffnen(mit_autoabrechnung.db_pfad))
    autos = {"Auto (Micra)": [{"name": "Micra", "von": "2027-01", "bis": "2027-02",
                               "km": {"Anna": 50, "Ben": 50, "Carla": 50, "Hausprojekt": 50}, "gesamt_km": 200}]}
    for n in ("Anna", "Ben", "Carla"):
        voll = bericht.kontoauszug(buch, n, "2027-02")
        kurz = bericht.kontoauszug_kurz(buch, n, "2027-02", autos)
        assert sum(z["betrag"] for z in kurz) == sum(p.betrag for p in voll)
        assert len(kurz) < len(voll) or n == "Anna"
    kurz = bericht.kontoauszug_kurz(buch, "Ben", "2027-02", autos)
    einkauf = [z for z in kurz if z["kategorie"] == "Einkauf" and z["art"] == "Kostenanteil"]
    # Ben: Einkauf 100 von 250 (Anna 100, Ben 100, Carla 50) = 40 % von (30 + 12) = 16,80 €
    assert len(einkauf) == 1 and einkauf[0]["betrag"] == -euro("16,80")
    assert "Anteil an 2 Ausgaben, zusammen 42,00 € – entspricht 40,0 %" in einkauf[0]["text"]
    assert [z["text"] for z in kurz if z["art"] == "ausgelegt"] == ["Brot"]
    auto = [z for z in kurz if z["art"] == "Auto"]
    assert len(auto) == 1 and "Micra (2027-01 bis 2027-02): 50 von 200 km selbst gefahren" in auto[0]["text"]
    assert "Anteil an den km für Kategorien" in auto[0]["text"]


def test_monatsbericht_pdf_kurz_und_vollstaendig(mit_autoabrechnung):
    c = mit_autoabrechnung
    url = "/monat/pdf?m=2027-02&personen=on"
    kurz, voll = c.get(url), c.get(url + "&vollstaendig=1")
    assert kurz.status_code == voll.status_code == 200
    assert "Monatsbericht_2027-02.pdf" in kurz.headers["Content-Disposition"]
    assert "Monatsbericht_vollstaendig_2027-02.pdf" in voll.headers["Content-Disposition"]
    assert seitenzahl(kurz.data) < seitenzahl(voll.data)              # Personen hintereinander statt je eine Seite
    assert "… als PDF (vollständig)" in c.get("/monat?m=2027-02").get_data(as_text=True)


def test_autoabrechnung_pdf(c):
    einzeln = c.get("/auto/Micra/export?von=2027-01&bis=2027-01&format=pdf")
    assert einzeln.status_code == 200 and einzeln.data.startswith(b"%PDF") and seitenzahl(einzeln.data) == 1
    alle = c.get("/auto/export?von=2027-01&bis=2027-02&format=pdf")
    assert alle.status_code == 200 and seitenzahl(alle.data) == 1          # nur 1 Fahrzeug: keine doppelte Gesamtseite
    assert c.get("/auto/Micra/export?von=2027-01&bis=2027-01").mimetype.endswith("sheet")   # Excel weiterhin


def test_menue_zum_teilen_und_pdf_knoepfe(c):
    s = c.get("/monat").get_data(as_text=True)                       # unter „Berichte“
    unter = s.split('<nav class="unter">')[1].split("</nav>")[0]
    assert "Zum Teilen" in unter and "Monatsberichte" in unter
    assert '<nav class="unter">' not in c.get("/").get_data(as_text=True)   # „Aktueller Monat“: ohne Unterleiste
    assert "… als PDF" in c.get("/monat?m=2027-01").get_data(as_text=True)
    assert "format=pdf" in c.get("/auto?von=2027-01&bis=2027-02").get_data(as_text=True)


# ----------------------------------------------------------------------------- Statistik: Kosten pro voller Anteil

def grundversorgung(neu_anteil: int | None = None, auszug: bool = False) -> Kassenbuch:
    """Januar: 10 Leute mit je 100, Ausgaben 300 €. Februar: Ausgaben 330 €, dazu
    neu_anteil = P11 zieht ein (mit diesem Anteil), auszug = P10 zieht Ende Januar aus."""
    personen = [Person(f"P{i}", eingezogen="2027-01") for i in range(1, 11)]
    anteile = [Anteil(p.name, "Grundversorgung", 100, "2027-01") for p in personen]
    if auszug:
        personen[-1].ausgezogen = "2027-01"
    if neu_anteil is not None:
        personen.append(Person("P11", eingezogen="2027-02"))
        anteile.append(Anteil("P11", "Grundversorgung", neu_anteil, "2027-02"))
    return Kassenbuch(personen=personen, anteile=anteile,
                      ausgaben=[Ausgabe("2027-01", euro("300"), "P1", "Grundversorgung"),
                                Ausgabe("2027-02", euro("330"), "P1", "Grundversorgung"),
                                Ausgabe("2027-02", euro("80"), "P1", "Auto (Micra)")])


MONATE = ["2027-01", "2027-02"]


def test_pro_anteil_einzug_ist_keine_preissteigerung():
    """Beispiel: absolut 300 → 330 € (+10 %), pro voller Anteil 30 → 30 € (±0 %)."""
    tabelle = bericht.kosten_pro_anteil(grundversorgung(neu_anteil=100), MONATE)
    g = tabelle["Grundversorgung"]
    assert g["koepfe"] == {"2027-01": 10, "2027-02": 11}
    assert g["werte"] == {"2027-01": 30, "2027-02": 30}
    v = bericht.vergleich(g["werte"], MONATE, "2027-02")
    assert v["aenderung"] == 0 and not v["auffaellig"]
    absolut = bericht.ausgaben_je_kategorie(grundversorgung(neu_anteil=100), MONATE)["Grundversorgung"]
    assert bericht.vergleich(absolut, MONATE, "2027-02")["aenderung"] == 10


def test_pro_anteil_halber_anteil_und_auszug():
    halb = bericht.kosten_pro_anteil(grundversorgung(neu_anteil=50), MONATE)["Grundversorgung"]
    assert halb["koepfe"]["2027-02"] == Fraction(21, 2)                  # 10,5 Köpfe
    assert halb["werte"]["2027-02"] == Fraction(330) / Fraction(21, 2)   # 31,43 €
    aus = bericht.kosten_pro_anteil(grundversorgung(auszug=True), MONATE)["Grundversorgung"]
    assert aus["koepfe"] == {"2027-01": 10, "2027-02": 9}                 # P10 zählt im Februar nicht mehr
    assert aus["werte"]["2027-02"] == Fraction(330, 9)


def test_pro_anteil_ohne_anteile_strich_und_keine_autos():
    buch = grundversorgung()
    buch.anteile = [Anteil(a.person, a.kategorie, 0 if a.gueltig_ab == "2027-02" else a.wert, a.gueltig_ab)
                    for a in buch.anteile] + [Anteil(f"P{i}", "Grundversorgung", 0, "2027-02") for i in range(1, 11)]
    tabelle = bericht.kosten_pro_anteil(buch, MONATE)
    assert "Auto (Micra)" not in tabelle                                 # Autos: keine Anteile, km zählen
    assert tabelle["Grundversorgung"]["werte"] == {"2027-01": 30, "2027-02": None}
    assert tabelle["Gesamt"]["werte"] == {"2027-01": 30, "2027-02": None}
    assert bericht.vergleich(tabelle["Gesamt"]["werte"], MONATE, "2027-02")["aenderung"] is None


def test_pro_anteil_auf_statistik_seite_excel_und_pdf(mit_autoabrechnung, monkeypatch):
    c = mit_autoabrechnung
    s = c.get("/statistik").get_data(as_text=True)
    tabelle = s[s.index('id="pro-anteil"'):s.index("Kontostände am Monatsende")]
    assert "Einkauf" in tabelle and "36,00 €" in tabelle and "÷ 2,5" in tabelle   # Januar: 90 € ÷ 2,5 Köpfe
    assert "Auto (Micra)" not in tabelle and "Gesamt" in tabelle
    from openpyxl import load_workbook
    blatt = load_workbook(BytesIO(c.get("/monat/export?m=2027-02&statistik=on").data))["Statistik"]
    werte = [z.value for zeile in blatt.iter_rows() for z in zeile]
    assert "Kosten pro voller Anteil" in werte and 16.8 in werte            # Februar: 42 € ÷ 2,5
    aufrufe = []
    echt = bericht.kosten_pro_anteil
    monkeypatch.setattr(bericht, "kosten_pro_anteil", lambda b, m: aufrufe.append(m) or echt(b, m))
    for extra in ("", "&vollstaendig=1"):
        assert c.get("/monat/pdf?m=2027-02&statistik=on" + extra).status_code == 200
    assert len(aufrufe) == 2

# ----------------------------------------------------------------------------- Statistik: wenn alle 100 eintragen würden

def test_alle_100_einer_mit_50():
    """10 Leute, P1 hat 50: Ø Anteil 95; 300 € ÷ 9,5 = 31,58 € statt 300 € ÷ 10 = 30 € → +1/19 = +5,3 %."""
    buch = zehn_personen({"P1": 50})
    buch.ausgaben = [Ausgabe("2027-01", euro("300"), "P2", "Einkauf")]
    w = bericht.wenn_alle_100(buch, ["2027-01"])["Einkauf"]
    assert w["anteil"] == 95 and w["wenn_alle"] == 30
    assert w["tatsaechlich"] == Fraction(300) / Fraction(19, 2)
    assert w["mehr"] == Fraction(30, 19) and w["prozent"] == Fraction(100, 19)
    assert anteil_text(w["anteil"]) == "95" and prozent_text(w["prozent"]) == "5,3 %"


def test_alle_100_alle_hundert_keine_mehrkosten_und_ohne_eintrag_zaehlt_null():
    buch = zehn_personen()
    buch.ausgaben = [Ausgabe("2027-01", euro("300"), "P2", "Einkauf")]
    assert bericht.wenn_alle_100(buch, ["2027-01"])["Einkauf"]["mehr"] == 0
    buch.personen.append(Person("P11", eingezogen="2027-01"))                 # wohnt hier, ohne Eintrag
    w = bericht.wenn_alle_100(buch, ["2027-01"])["Einkauf"]
    assert w["anteil"] == Fraction(1000, 11) and w["wenn_alle"] == Fraction(300, 11) and w["tatsaechlich"] == 30


def test_alle_100_ausgezogene_zaehlen_nicht_und_zeitraum():
    buch = grundversorgung(auszug=True)                                     # P10 zieht Ende Januar aus
    jan, feb = (bericht.wenn_alle_100(buch, [m])["Grundversorgung"] for m in MONATE)
    assert jan["wenn_alle"] == 30 and feb["wenn_alle"] == Fraction(330, 9) and feb["anteil"] == 100
    beide = bericht.wenn_alle_100(buch, MONATE)["Grundversorgung"]
    assert beide["monate"] == 2 and beide["wenn_alle"] == (30 + Fraction(330, 9)) / 2   # Monate zählen gleich
    assert "Auto (Micra)" not in bericht.wenn_alle_100(buch, MONATE)
    alle = [f"2027-{i:02d}" for i in range(1, 10)]                          # 2027-09 ist offen
    assert bericht.abgeschlossene_monate(alle, "2027-09") == alle[:-1]
    assert bericht.abgeschlossene_monate(alle, "2027-03") == alle[:3]
    assert bericht.abgeschlossene_monate(["2027-01"], "2027-01") == ["2027-01"]
    titel = [t for t, _ in bericht.wenn_alle_100_zeitraeume(buch, alle, "2027-09")]
    assert titel == ["letzte 6 Monate – seit März 2027 (6 Monate)", "ganzer Zeitraum – seit Januar 2027 (8 Monate)"]


def test_alle_100_auf_seite_excel_pdf_und_bild(mit_autoabrechnung, monkeypatch):
    c = mit_autoabrechnung
    s = c.get("/statistik").get_data(as_text=True)
    teil = s[s.index("Wenn alle 100 eintragen"):s.index("Kontostände am Monatsende")]
    # Januar: Einkauf 90 €, 3 Leute, Anteile 250 → Ø 83,3; 90 ÷ 3 = 30,00 € statt 90 ÷ 2,5 = 36,00 €
    assert "im Januar 2027 (1 Monat)" in teil and "83,3" in teil and "30,00 €" in teil and "+6,00 €" in teil
    blatt = load_workbook(BytesIO(c.get("/monat/export?m=2027-02&statistik=on").data))["Statistik"]
    werte = [z.value for zeile in blatt.iter_rows() for z in zeile]
    assert any(isinstance(w, str) and w.startswith("Wenn alle 100") for w in werte) and 6.0 in werte
    aufrufe = []
    echt = bericht.wenn_alle_100
    monkeypatch.setattr(bericht, "wenn_alle_100", lambda b, m: aufrufe.append(m) or echt(b, m))
    assert c.get("/monat/pdf?m=2027-02&statistik=on").status_code == 200
    assert aufrufe == [["2027-01"]]                       # nur abgeschlossene Monate (Februar ist offen)
    aufrufe.clear()
    bild = c.get("/teilen/anteile.png?m=2027-02")
    assert bild.status_code == 200 and aufrufe == [["2027-01"]]