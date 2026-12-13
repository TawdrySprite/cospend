"""
Rechenbeispiele für logik.py.

Jede Funktion, die mit 'test_' beginnt, ist ein Beispiel. pytest führt alle aus.
'assert X == Y' heißt: "Hier muss X genau Y sein, sonst ist etwas falsch."
Alle Beispiele lassen sich mit Papier und Taschenrechner nachrechnen.
"""

from datetime import date
from fractions import Fraction

import pytest

from wg_kasse.logik import (
    SPENDENTOPF, Anteil, AusSpendentopf, Ausgabe, Einnahme, Fehler, Kassenbuch, NachGewichten, NachSchluessel,
    Person, Spende, Teil, Storno, Umbuchung, Zahlung, euro, kontostaende, kontrolle, verteile,
)
from wg_kasse.anzeige import anzeigen
from wg_kasse.monate import naechster_monat


def wg_mit_drei_personen() -> Kassenbuch:
    """Anna, Ben, Carla. Alle zahlen voll (100) bei Einkauf und Hausprojekt, ab Jan 2027."""
    buch = Kassenbuch(personen=[Person("Anna"), Person("Ben"), Person("Carla")])
    for name in ["Anna", "Ben", "Carla"]:
        buch.anteile.append(Anteil(name, "Einkauf", 100, "2027-01"))
        buch.anteile.append(Anteil(name, "Hausprojekt", 100, "2027-01"))
    return buch


# --- Beträge -----------------------------------------------------------------

def test_betraege_werden_exakt_gelesen():
    assert euro("12,34") == Fraction(1234, 100)
    assert euro("12.34") == Fraction(1234, 100)
    assert euro("1.234,56") == Fraction(123456, 100)


def test_ungenaue_kommazahlen_werden_abgelehnt():
    with pytest.raises(Fehler):
        euro(12.34)


def test_anzeige_rundet_nur_fuer_das_auge():
    assert anzeigen(Fraction(100, 3)) == "33,33 €"
    assert anzeigen(Fraction(200, 3)) == "66,67 €"
    assert anzeigen(euro("-1234,5")) == "-1.234,50 €"


# --- Regel 3.1: Verteilen ------------------------------------------------------

def test_verteilen_nach_anteilen():
    # 40 € bei Anteilen 100 / 50 / 50  ->  20 / 10 / 10
    assert verteile(euro("40"), {"A": 100, "B": 50, "C": 50}) == {
        "A": euro("20"), "B": euro("10"), "C": euro("10")}


def test_drittel_bleiben_exakt_kein_cent_geht_verloren():
    ergebnis = verteile(euro("100"), {"A": 1, "B": 1, "C": 1})
    assert ergebnis["A"] == Fraction(100, 3)
    assert sum(ergebnis.values()) == 100          # genau 100, nicht 99,99


def test_anteil_null_zahlt_nichts():
    assert verteile(euro("30"), {"A": 100, "B": 0}) == {"A": euro("30")}


# --- Ausgaben und Kontostände ------------------------------------------------

def test_einfache_ausgabe():
    # Anna kauft für 30 € ein. Alle drei haben Anteil 100 -> jeder trägt 10 €.
    # Anna: +30 ausgelegt − 10 eigener Anteil = +20. Ben und Carla: je −10.
    buch = wg_mit_drei_personen()
    buch.ausgaben.append(Ausgabe("2027-01", euro("30"), "Anna", "Einkauf"))
    stand = kontostaende(buch)
    assert stand["Anna"] == euro("20")
    assert stand["Ben"] == euro("-10")
    assert stand["Carla"] == euro("-10")


def test_neue_anteile_gelten_erst_ab_ihrem_monat():
    # Ab Februar zahlt Anna nur noch 50 statt 100.
    buch = wg_mit_drei_personen()
    buch.anteile.append(Anteil("Anna", "Einkauf", 50, "2027-02"))
    buch.ausgaben.append(Ausgabe("2027-01", euro("30"), "Ben", "Einkauf"))   # Jan: 10/10/10
    buch.ausgaben.append(Ausgabe("2027-02", euro("50"), "Ben", "Einkauf"))   # Feb: 10/20/20
    stand = kontostaende(buch)
    assert stand["Anna"] == euro("-20")                  # −10 (Jan) −10 (Feb)
    assert stand["Carla"] == euro("-30")                 # −10 (Jan) −20 (Feb)
    assert stand["Ben"] == euro("50")                    # +80 ausgelegt −10 −20


def test_kontostand_bis_monat():
    buch = wg_mit_drei_personen()
    buch.ausgaben.append(Ausgabe("2027-01", euro("30"), "Anna", "Einkauf"))
    buch.ausgaben.append(Ausgabe("2027-02", euro("30"), "Anna", "Einkauf"))
    assert kontostaende(buch, bis_monat="2027-01")["Ben"] == euro("-10")
    assert kontostaende(buch, bis_monat="2027-02")["Ben"] == euro("-20")


def test_ausgezogene_person_zaehlt_nicht_mehr_mit():
    buch = wg_mit_drei_personen()
    buch.personen[2].ausgezogen = "2027-01"              # Carla wohnt nur bis Januar hier
    buch.ausgaben.append(Ausgabe("2027-02", euro("30"), "Anna", "Einkauf"))
    stand = kontostaende(buch)
    assert stand["Carla"] == 0
    assert stand["Ben"] == euro("-15")


def test_startsaldo_wird_beruecksichtigt():
    buch = wg_mit_drei_personen()
    buch.personen[0].startsaldo = euro("100")
    buch.ausgaben.append(Ausgabe("2027-01", euro("30"), "Ben", "Einkauf"))
    assert kontostaende(buch)["Anna"] == euro("90")


# --- Teile ---------------------------------------------------------------------

def test_reifen_in_drei_teilen():
    # Ben bezahlt neue Reifen für 400 €:
    #   50 % nach km  (Anna 3000 km, Ben 1000 km)  = 200 € -> Anna 150, Ben 50
    #   25 % aus dem Spendentopf                    = 100 €
    #   25 % nach Hausprojekt-Schlüssel (100/100/100) = 100 € -> je 33,33…
    buch = wg_mit_drei_personen()
    buch.spendentopf_start = euro("500")
    buch.ausgaben.append(Ausgabe("2027-03", euro("400"), "Ben", "Auto", teile=[
        Teil(NachGewichten({"Anna": 3000, "Ben": 1000}), prozent=50),
        Teil(AusSpendentopf(), prozent=25),
        Teil(NachSchluessel("Hausprojekt"), prozent=25),
    ]))
    stand = kontostaende(buch)
    drittel = Fraction(100, 3)
    assert stand["Anna"] == -150 - drittel
    assert stand["Ben"] == 400 - 50 - drittel
    assert stand["Carla"] == -drittel
    assert stand[SPENDENTOPF] == euro("400")             # 500 − 100


def test_teile_muessen_genau_100_prozent_ergeben():
    buch = wg_mit_drei_personen()
    buch.ausgaben.append(Ausgabe("2027-01", euro("100"), "Anna", "Einkauf", teile=[
        Teil(NachSchluessel("Einkauf"), prozent=60),
        Teil(AusSpendentopf(), prozent=30),               # zusammen nur 90 %
    ]))
    with pytest.raises(Fehler, match="Teile ergeben"):
        kontostaende(buch)


def test_teile_als_betrag():
    # So bucht die Autoabrechnung: Teile mit festen Beträgen (70 € nach km, 30 € aus dem Spendentopf).
    buch = wg_mit_drei_personen()
    buch.ausgaben.append(Ausgabe("2027-01", euro("100"), "Anna", "Sonstiges", teile=[
        Teil(NachGewichten({"Ben": 5, "Carla": 2}), betrag=euro("70")),
        Teil(AusSpendentopf(), betrag=euro("30")),
    ]))
    stand = kontostaende(buch)
    assert stand["Anna"] == euro("100")
    assert stand["Ben"] == euro("-50")
    assert stand["Carla"] == euro("-20")
    assert stand[SPENDENTOPF] == euro("-30")


def test_von_hand_aufteilen_gibt_es_nicht_mehr():
    """Nur Schlüssel, Spendentopf und km-Gewichte."""
    import wg_kasse.logik as logik
    assert not hasattr(logik, "Gleichmaessig") and not hasattr(logik, "FesteBetraege")
    assert "teile" not in Einnahme.__dataclass_fields__


# --- Einnahmen, Zahlungen, Spenden -------------------------------------------

def test_erstattung_der_gmbh_wird_gutgeschrieben():
    # 90 € von der GmbH aufs Revolut-Konto, verteilt nach Hausprojekt-Schlüssel.
    buch = wg_mit_drei_personen()
    buch.einnahmen.append(Einnahme(date(2027, 1, 20), euro("90"), "Hausprojekt", von="GmbH"))
    stand = kontostaende(buch)
    assert stand["Anna"] == stand["Ben"] == stand["Carla"] == euro("30")
    assert kontrolle(buch) == euro("90")                 # Revolut: +90


def test_zahlungen_einzahlung_und_erstattung():
    buch = wg_mit_drei_personen()
    buch.zahlungen.append(Zahlung("Anna", date(2027, 1, 3), euro("229"), "Vorauszahlung"))
    buch.zahlungen.append(Zahlung("Anna", date(2027, 1, 30), euro("-100"), "Erstattung"))
    assert kontostaende(buch)["Anna"] == euro("129")


def test_anonyme_spende_und_ausgabe_aus_spendentopf():
    buch = wg_mit_drei_personen()
    buch.spenden.append(Spende(date(2027, 1, 5), euro("5"), zweck="Gäste, Küche"))
    buch.ausgaben.append(Ausgabe("2027-01", euro("3"), "Carla", "Hausprojekt",
                                 teile=[Teil(AusSpendentopf(), prozent=100)]))
    stand = kontostaende(buch)
    assert stand[SPENDENTOPF] == euro("2")
    assert stand["Carla"] == euro("3")                   # bekommt ihre Auslage gutgeschrieben
    assert stand["Anna"] == 0                            # trägt nichts


# --- Regel 3.5: Kontrolle gegen Revolut --------------------------------------

def test_kontrolle_ein_ganzer_monat():
    buch = wg_mit_drei_personen()
    buch.personen[0].startsaldo = euro("50")
    buch.spendentopf_start = euro("100")
    buch.ausgaben.append(Ausgabe("2027-01", euro("33,33"), "Anna", "Einkauf"))
    buch.ausgaben.append(Ausgabe("2027-01", euro("10"), "Ben", "Hausprojekt",
                                 teile=[Teil(AusSpendentopf(), prozent=100)]))
    buch.einnahmen.append(Einnahme(date(2027, 1, 9), euro("20"), "Hausprojekt"))
    buch.zahlungen.append(Zahlung("Carla", date(2027, 1, 2), euro("60")))
    buch.spenden.append(Spende(date(2027, 1, 4), euro("110"), spender="Sarah"))
    # Revolut: 50 + 100 + 20 + 60 + 110 = 340 (privat ausgelegtes Geld berührt das Konto nicht)
    assert kontrolle(buch) == euro("340")


def test_umbuchung_aendert_nicht_den_revolut_stand():
    # Rest von 0,0066… € wird von Anna in den Spendentopf umgebucht.
    buch = wg_mit_drei_personen()
    rest = Fraction(2, 300)
    buch.umbuchungen.append(Umbuchung("2027-01", "Anna", SPENDENTOPF, rest, "Rundungsausgleich"))
    stand = kontostaende(buch)
    assert stand["Anna"] == -rest
    assert stand[SPENDENTOPF] == rest
    assert kontrolle(buch) == 0                          # Revolut unverändert


def test_storno_macht_exakt_rueckgaengig_mit_alten_anteilen():
    # Januar: 30 € Einkauf, alle drei je 10 €. Ab Februar zahlt Anna nur noch 50.
    # Im Februar wird die Januar-Ausgabe storniert -> genau die Januar-Anteile zurück.
    buch = wg_mit_drei_personen()
    buch.anteile.append(Anteil("Anna", "Einkauf", 50, "2027-02"))
    falsch = Ausgabe("2027-01", euro("30"), "Ben", "Einkauf")
    buch.ausgaben.append(falsch)
    buch.zahlungen.append(Zahlung("Carla", date(2027, 1, 5), euro("40")))
    buch.stornos.append(Storno("2027-02", falsch, "doppelt eingetragen"))
    stand = kontostaende(buch)
    assert stand["Anna"] == 0 and stand["Ben"] == 0
    assert kontostaende(buch, "2027-01")["Ben"] == euro("20")     # im Januar stand es noch drin
    buch.stornos.append(Storno("2027-02", buch.zahlungen[0], "Zahlung war von Ben"))
    assert kontostaende(buch)["Carla"] == 0
    assert kontrolle(buch) == 0                                  # auch Revolut: Zahlung herausgenommen
    assert kontrolle(buch, "2027-01") == euro("40")


def test_naechster_monat():
    assert naechster_monat("2027-01") == "2027-02"
    assert naechster_monat("2027-12") == "2028-01"


# --- Fehlermeldungen -----------------------------------------------------------

def test_kategorie_ohne_anteile_wird_gemeldet():
    buch = wg_mit_drei_personen()
    buch.ausgaben.append(Ausgabe("2027-01", euro("10"), "Anna", "Katzen"))
    with pytest.raises(Fehler, match="Katzen"):
        kontostaende(buch)


def test_tippfehler_im_namen_wird_gemeldet():
    buch = wg_mit_drei_personen()
    buch.ausgaben.append(Ausgabe("2027-01", euro("10"), "Anan", "Einkauf"))
    with pytest.raises(Fehler, match="Anan"):
        kontostaende(buch)


def test_anteil_ueber_100_wird_gemeldet():
    buch = wg_mit_drei_personen()
    buch.anteile.append(Anteil("Ben", "Kaffee", 150, "2027-01"))
    with pytest.raises(Fehler, match="150"):
        kontostaende(buch)
