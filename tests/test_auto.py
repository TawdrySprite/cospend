"""
Rechenbeispiele für auto.py.

Die Autoabrechnung erzeugt Ausgaben. Um das Ergebnis zu sehen, kommen diese Ausgaben
in ein Kassenbuch, und logik.py rechnet die Kontostände aus – genau wie später im Programm.
"""

from datetime import date
from fractions import Fraction

import pytest

from wg_kasse.auto import (
    Fahrt, Fahrzeug, Fixkosten, SonstigeKosten, Tankung, abrechnen,
    anzahl_monate, gemeinsame_monate, km_pro_nutzer, offener_rest,
)
from wg_kasse.logik import (
    SPENDENTOPF, Anteil, AusSpendentopf, Fehler, Kassenbuch, NachSchluessel, Person, Teil,
    euro, kontostaende, kontrolle,
)

KATEGORIEN = ["Hausprojekt", "Hühner"]
MICRA = Fahrzeug("Micra", "Auto (Micra)", km_start=1000)


def personen():
    return [Person("Anna"), Person("Ben"), Person("Carla")]


def staende(abrechnung, personen_liste=None, spendentopf=Fraction(0)) -> dict:
    """Bucht die Ausgaben der Abrechnung in ein leeres Kassenbuch und gibt die Kontostände zurück.
    Hausprojekt- und Hühner-Schlüssel: alle drei mit 100."""
    personen_liste = personen_liste or personen()
    buch = Kassenbuch(personen=personen_liste, ausgaben=abrechnung.ausgaben, spendentopf_start=spendentopf)
    for p in personen_liste:
        for kat in KATEGORIEN:
            buch.anteile.append(Anteil(p.name, kat, 100, "2027-01"))
    kontrolle(buch)                       # Summe bleibt immer exakt erhalten
    return kontostaende(buch)


# --- Zeiträume -----------------------------------------------------------------

def test_monate_zaehlen():
    assert anzahl_monate("2027-01", "2027-03") == 3
    assert anzahl_monate("2026-11", "2027-02") == 4
    assert gemeinsame_monate("2027-01", "2027-12", "2027-04", "2027-06") == 3
    assert gemeinsame_monate("2027-01", "2027-12", "2028-01", "2028-03") == 0


# --- Kilometer -----------------------------------------------------------------

def test_km_werden_auf_mitfahrer_verteilt():
    # Start 1000 km.  1000->1100 Anna (100)  |  1100->1160 Anna+Ben (je 30)  |  1160->1200 Hausprojekt (40)
    fahrten = [Fahrt(date(2027, 1, 5), 1100, ["Anna"]),
               Fahrt(date(2027, 1, 9), 1160, ["Anna", "Ben"]),
               Fahrt(date(2027, 2, 1), 1200, ["Hausprojekt"])]
    assert km_pro_nutzer(MICRA, fahrten, None, None) == {"Anna": 130, "Ben": 30, "Hausprojekt": 40}
    assert km_pro_nutzer(MICRA, fahrten, "2027-02", "2027-02") == {"Hausprojekt": 40}


def test_km_stand_muss_steigen():
    fahrten = [Fahrt(date(2027, 1, 5), 1100, ["Anna"]), Fahrt(date(2027, 1, 9), 1100, ["Ben"])]
    with pytest.raises(Fehler, match="nicht größer"):
        km_pro_nutzer(MICRA, fahrten, None, None)


def test_unbekannter_mitfahrer_wird_gemeldet():
    fahrten = [Fahrt(date(2027, 1, 5), 1100, ["Anan"])]
    with pytest.raises(Fehler, match="Anan"):
        abrechnen(MICRA, fahrten, [], [], [], personen(), KATEGORIEN, "2027-01", "2027-03")


# --- Tanken ----------------------------------------------------------------------

def test_tanken_nach_km():
    # Anna 60 km, Ben 40 km. Anna tankt für 100 € -> Anna trägt 60, Ben 40.
    fahrten = [Fahrt(date(2027, 1, 5), 1060, ["Anna"]), Fahrt(date(2027, 1, 9), 1100, ["Ben"])]
    a = abrechnen(MICRA, fahrten, [Tankung(date(2027, 1, 10), euro("100"), "Anna")], [], [],
                  personen(), KATEGORIEN, "2027-01", "2027-03")
    s = staende(a)
    assert s["Anna"] == euro("40")                       # +100 − 60
    assert s["Ben"] == euro("-40")
    assert s["Carla"] == 0                               # nicht gefahren
    assert a.preis_pro_km == 1                           # 100 € / 100 km


def test_hausprojekt_fahrten_nach_hausprojekt_schluessel():
    # Anna 50 km, Hausprojekt 50 km. Ben tankt 60 €.
    # Anna trägt 30 (ihre km) + 10 (1/3 vom Hausprojekt-Anteil 30). Ben und Carla je 10.
    fahrten = [Fahrt(date(2027, 1, 5), 1050, ["Anna"]), Fahrt(date(2027, 1, 9), 1100, ["Hausprojekt"])]
    a = abrechnen(MICRA, fahrten, [Tankung(date(2027, 1, 10), euro("60"), "Ben")], [], [],
                  personen(), KATEGORIEN, "2027-01", "2027-03")
    s = staende(a)
    assert s["Anna"] == euro("-40")
    assert s["Ben"] == euro("50")                        # +60 − 10
    assert s["Carla"] == euro("-10")


def test_ausgezogene_person_mit_offenem_konto_zahlt_ihre_km():
    # Carla ist 50 km gefahren und im Februar ausgezogen, ihr Konto ist aber noch offen.
    leute = [Person("Anna"), Person("Ben"), Person("Carla", ausgezogen="2027-02")]
    fahrten = [Fahrt(date(2027, 1, 5), 1050, ["Anna"]), Fahrt(date(2027, 1, 9), 1100, ["Carla"])]
    a = abrechnen(MICRA, fahrten, [Tankung(date(2027, 1, 10), euro("100"), "Anna")], [], [],
                  leute, KATEGORIEN, "2027-01", "2027-03")
    s = staende(a, leute)
    assert s["Anna"] == euro("50")                       # +100 − 50
    assert s["Carla"] == euro("-50")                     # zahlt ihre km


def test_endabgerechnete_person_wird_nicht_mehr_belastet():
    # Wie oben, aber Carlas Konto ist schon geschlossen: die anderen tragen ihre km.
    leute = [Person("Anna"), Person("Ben"), Person("Carla", ausgezogen="2027-02", endabgerechnet="2027-03")]
    fahrten = [Fahrt(date(2027, 1, 5), 1050, ["Anna"]), Fahrt(date(2027, 1, 9), 1100, ["Carla"])]
    a = abrechnen(MICRA, fahrten, [Tankung(date(2027, 1, 10), euro("100"), "Anna")], [], [],
                  leute, KATEGORIEN, "2027-01", "2027-03")
    s = staende(a, leute)
    assert s["Anna"] == 0                                # trägt jetzt alles selbst
    assert s["Carla"] == 0


def test_ohne_fahrten_keine_verteilung_nach_nutzung():
    with pytest.raises(Fehler, match="keine Fahrten"):
        abrechnen(MICRA, [], [Tankung(date(2027, 1, 10), euro("50"), "Anna")], [], [],
                  personen(), KATEGORIEN, "2027-01", "2027-03")


# --- Fixkosten -------------------------------------------------------------------

def test_versicherung_wird_nur_anteilig_verrechnet():
    # 120 € für das ganze Jahr 2027, bezahlt von Ben. Abrechnung Q1 -> 3/12 = 30 €.
    fahrten = [Fahrt(date(2027, 1, 5), 1100, ["Anna"])]
    versicherung = Fixkosten("Versicherung", euro("120"), "Ben", "2027-01", "2027-12")
    a = abrechnen(MICRA, fahrten, [], [versicherung], [], personen(), KATEGORIEN, "2027-01", "2027-03")
    s = staende(a)
    assert s["Ben"] == euro("30")                        # bekommt nur 3/12 gutgeschrieben
    assert s["Anna"] == euro("-30")                      # einzige Nutzerin im Quartal
    assert offener_rest(versicherung, "2027-03") == euro("90")
    assert offener_rest(versicherung, "2027-12") == 0


# --- Verschleiß --------------------------------------------------------------------

def test_verschleisspauschale_an_den_halter():
    # 0,05 €/km, Anna 100 km, Ben 100 km -> 10 € an Halter Anna. Anna trägt 5, Ben 5.
    auto = Fahrzeug("Daniels Auto", "Auto (Daniel)", 1000, halter="Anna", verschleiss_pro_km=euro("0,05"))
    fahrten = [Fahrt(date(2027, 1, 5), 1100, ["Anna"]), Fahrt(date(2027, 1, 9), 1200, ["Ben"])]
    a = abrechnen(auto, fahrten, [], [], [], personen(), KATEGORIEN, "2027-01", "2027-03")
    s = staende(a)
    assert a.verschleiss == euro("10")
    assert s["Anna"] == euro("5")
    assert s["Ben"] == euro("-5")


def test_micra_ohne_pauschale_hat_keinen_verschleiss():
    fahrten = [Fahrt(date(2027, 1, 5), 1100, ["Anna"])]
    a = abrechnen(MICRA, fahrten, [], [], [], personen(), KATEGORIEN, "2027-01", "2027-03")
    assert a.verschleiss == 0
    assert a.ausgaben == []


# --- Sonstige Kosten: wie Tanken nach km im Abrechnungszeitraum ----------------------

def test_reifen_nach_km_im_abrechnungszeitraum():
    # Im Vorjahr ist nur Ben gefahren, im Abrechnungsquartal nur Anna: Anna trägt die ganzen 200.
    fahrten = [Fahrt(date(2026, 6, 1), 1100, ["Ben"]), Fahrt(date(2027, 2, 1), 1200, ["Anna"])]
    reifen = SonstigeKosten(date(2027, 3, 1), euro("200"), "Carla", "Neue Reifen")   # ohne Teile
    a = abrechnen(MICRA, fahrten, [], [], [reifen], personen(), KATEGORIEN, "2027-01", "2027-03")
    s = staende(a)
    assert s["Anna"] == euro("-200")
    assert s["Ben"] == 0
