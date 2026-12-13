"""
Vergleich mit der echten Excel: "CoSpend 2026", Blätter "Ausgaben Januar" und "Abrechnung Januar".

Die Ausgaben und Anteile sind 1:1 aus der Excel abgeschrieben.
Erwartet wird für jede Person die Summe der Spalten C bis K aus "Abrechnung Januar"
(= ausgelegt minus Anteil, OHNE Rückstand Vormonat und Vorauszahlung).

Die Excel rundet jeden Wert auf ganze Cent (bei Schulden immer aufgerundet).
Das Programm rundet nicht. Erlaubt ist daher höchstens 1 Cent pro Kategorie,
bei 9 Kategorien also höchstens 9 Cent pro Person.
"""

from fractions import Fraction

from wg_kasse.logik import Anteil, Ausgabe, Kassenbuch, Person, euro, kontostaende

KATEGORIEN = ["Grundversorgung", "Vegan", "Haushaltsmittel", "Hühner", "Kaffee",
              "Katzen", "Hausprojekt", "Nebenkosten (Internet)", "Fancy Getränke"]

# "Abrechnung Januar", Zeilen 35–52 (Reihenfolge wie KATEGORIEN)
ANTEILE = {
    "Linette":      [75, 75, 100, 0, 0, 100, 100, 100, 10],
    "Joana":        [100, 75, 100, 100, 0, 20, 100, 100, 0],
    "Maxim":        [100, 100, 100, 50, 100, 50, 100, 100, 100],
    "Paul":         [100, 100, 100, 100, 100, 50, 100, 100, 100],
    "Raimon":       [100, 100, 100, 50, 100, 50, 100, 100, 0],
    "Sona":         [50, 20, 100, 50, 0, 100, 100, 100, 50],
    "Daniel":       [100, 100, 100, 100, 0, 100, 100, 100, 100],
    "Thieß":        [50, 0, 100, 50, 100, 0, 100, 100, 0],
    "Timo":         [100, 100, 100, 10, 0, 100, 100, 100, 100],
    "Vanessa":      [80, 80, 100, 80, 0, 100, 100, 100, 30],
    "Robin":        [100, 100, 100, 50, 0, 50, 100, 100, 15],
    "Max Dietrich": [100, 100, 100, 100, 0, 20, 100, 100, 0],
    "Marcel":       [100, 100, 100, 100, 100, 100, 100, 100, 0],
    "Alessa":       [20, 20, 100, 0, 0, 0, 100, 100, 0],
    "Denja":        [100, 100, 100, 80, 0, 80, 100, 100, 0],
    "Denis":        [100, 0, 100, 0, 100, 50, 0, 100, 100],
}

# "Ausgaben Januar", Zeilen 2–38
AUSGABEN = [
    ("Sona", "Grundversorgung", "50"), ("Max Dietrich", "Hausprojekt", "20"),
    ("Timo", "Haushaltsmittel", "71,4"), ("Timo", "Vegan", "13"),
    ("Timo", "Grundversorgung", "6"), ("Denja", "Grundversorgung", "6"),
    ("Max Dietrich", "Haushaltsmittel", "12,95"), ("Max Dietrich", "Kaffee", "41,98"),
    ("Max Dietrich", "Grundversorgung", "6,87"), ("Timo", "Haushaltsmittel", "28"),
    ("Max Dietrich", "Hausprojekt", "47,76"), ("Denja", "Grundversorgung", "2"),
    ("Timo", "Vegan", "16"), ("Timo", "Haushaltsmittel", "7"),
    ("Daniel", "Grundversorgung", "10,56"), ("Daniel", "Hausprojekt", "21,99"),
    ("Timo", "Fancy Getränke", "50"), ("Joana", "Grundversorgung", "65"),
    ("Timo", "Vegan", "8"), ("Daniel", "Grundversorgung", "85,21"),
    ("Timo", "Vegan", "20"), ("Timo", "Vegan", "7,2"),
    ("Denja", "Grundversorgung", "2,5"), ("Timo", "Grundversorgung", "15"),
    ("Daniel", "Fancy Getränke", "6,39"), ("Timo", "Vegan", "20"),
    ("Timo", "Fancy Getränke", "47"), ("Timo", "Nebenkosten (Internet)", "35"),
    ("Maxim", "Nebenkosten (Internet)", "18,36"), ("Daniel", "Hausprojekt", "52,64"),
    ("Sona", "Haushaltsmittel", "6"), ("Sona", "Grundversorgung", "6"),
    ("Timo", "Grundversorgung", "9"), ("Max Dietrich", "Grundversorgung", "9"),
    ("Max Dietrich", "Grundversorgung", "33,42"), ("Max Dietrich", "Kaffee", "39,98"),
    ("Max Dietrich", "Grundversorgung", "27,1"),
]

# "Abrechnung Januar": Summe der Spalten C–K je Person (aus der Excel)
EXCEL_ERGEBNIS = {
    "Linette": "-45,99", "Joana": "14,65", "Maxim": "-64,53", "Paul": "-82,90",
    "Raimon": "-65,81", "Sona": "19,20", "Daniel": "107,56", "Thieß": "-46,48",
    "Timo": "283,38", "Vanessa": "-50,99", "Robin": "-54,72", "Max Dietrich": "186,93",
    "Marcel": "-65,81", "Alessa": "-26,98", "Denja": "-41,65", "Denis": "-66,20",
}


def januar_buch() -> Kassenbuch:
    buch = Kassenbuch(personen=[Person(name) for name in ANTEILE])
    for name, werte in ANTEILE.items():
        for kategorie, wert in zip(KATEGORIEN, werte):
            buch.anteile.append(Anteil(name, kategorie, wert, "2026-01"))
    for wer, kategorie, betrag in AUSGABEN:
        buch.ausgaben.append(Ausgabe("2026-01", euro(betrag), wer, kategorie))
    return buch


def test_gesamtausgaben_wie_in_der_excel():
    # "Ausgaben Januar", Zelle O24
    assert sum(euro(b) for _, _, b in AUSGABEN) == euro("924,31")


def test_jede_person_wie_in_der_excel_bis_auf_rundung():
    stand = kontostaende(januar_buch())
    for name, excel in EXCEL_ERGEBNIS.items():
        abweichung = abs(stand[name] - euro(excel))
        assert abweichung <= euro("0,09"), f"{name}: Programm {float(stand[name]):.4f}, Excel {excel}"


def test_programm_verteilt_exakt_ohne_ueberschuss():
    # Die Excel hatte im Januar 0,34 € Rundungs-Überschuss. Das Programm hat genau 0.
    stand = kontostaende(januar_buch())
    assert sum(stand.values()) == 0
