"""
Vergleich mit der echten Excel: "Autoabrechnung(Daniel) 7-9.2026.xlsx".

Fahrtenbuch (Blatt "Ausgaben", Zeilen 3–70) und Tankungen (Spalten Q/R) sind 1:1 abgeschrieben.
Die Fahrten haben in der Excel kein Datum, daher bekommen alle den 01.08.2026.
Steuer (42 €) und Versicherung (577,68 €) waren in der Excel als 3/12 "getankt von Daniel"
eingetragen. Hier stehen sie als Jahres-Fixkosten, und das Programm rechnet die 3/12 selbst.

Erwartet wird Spalte L ("Eintragung für Cospend") aus dem Blatt "Abrechnung".
Die Excel rundet in drei Spalten auf Cent, daher sind bis zu 3 Cent Abweichung erlaubt.
"""

from datetime import date
from fractions import Fraction

from wg_kasse.auto import Fahrt, Fahrzeug, Fixkosten, Tankung, abrechnen
from wg_kasse.logik import Anteil, Kassenbuch, Person, euro, kontostaende, kontrolle

PERSONEN = ["Linette", "Joana", "Maxim", "Paul", "Raimon", "Sona", "Daniel", "Thieß", "Timo",
            "Vanessa", "Robin", "Max Dietrich", "Marcel", "Alessa", "Denja", "Robin Maßmann"]
KATEGORIEN = ["Hausprojekt", "Katzen", "Hühner"]

AUTO = Fahrzeug("Daniels Auto", "Auto (Daniel)", km_start=131917,
                halter="Daniel", verschleiss_pro_km=euro("0,05"))

# (km-Stand am Ende, Mitfahrer) – Zeilen 3 bis 70
FAHRTENBUCH = [
    (132123, ["Daniel"]), (132156, ["Hausprojekt"]), (132258, ["Daniel"]), (132380, ["Sona", "Joana"]),
    (132397, ["Hausprojekt"]), (132428, ["Sona"]), (132590, ["Daniel"]), (132599, ["Maxim", "Maxim"]),
    (132651, ["Daniel"]), (132681, ["Joana"]), (132843, ["Daniel"]), (132876, ["Hausprojekt"]),
    (132909, ["Daniel"]), (133053, ["Hausprojekt"]), (133110, ["Max Dietrich"]), (133161, ["Hausprojekt"]),
    (133316, ["Daniel"]), (133327, ["Hausprojekt"]), (133352, ["Max Dietrich", "Paul"]),
    (133383, ["Hausprojekt"]), (133453, ["Daniel"]), (133486, ["Joana"]), (133550, ["Daniel"]),
    (133573, ["Linette"]), (133607, ["Daniel"]), (133621, ["Hausprojekt"]), (133726, ["Daniel"]),
    (133776, ["Robin", "Linette"]), (133867, ["Daniel"]), (133899, ["Joana"]), (133964, ["Daniel"]),
    (134008, ["Hausprojekt"]), (134041, ["Daniel"]), (134042, ["Max Dietrich"]), (134058, ["Hausprojekt"]),
    (134090, ["Max Dietrich"]), (134128, ["Linette"]), (134293, ["Daniel"]), (134361, ["Hausprojekt"]),
    (134456, ["Joana"]), (134489, ["Joana", "Daniel"]), (134567, ["Joana"]), (134647, ["Hausprojekt"]),
    (134736, ["Linette"]), (134828, ["Joana"]), (134859, ["Daniel", "Joana"]), (134947, ["Hausprojekt"]),
    (135218, ["Thieß"]), (135249, ["Joana", "Daniel"]), (135282, ["Paul"]), (135302, ["Hausprojekt"]),
    (135377, ["Denja", "Joana", "Daniel"]), (135423, ["Paul"]), (135446, ["Joana"]),
    (135485, ["Joana", "Daniel"]), (135693, ["Daniel"]), (135801, ["Daniel", "Joana"]), (136004, ["Daniel"]),
    (136015, ["Linette"]), (136053, ["Maxim", "Joana", "Daniel", "Max Dietrich"]), (136261, ["Daniel"]),
    (136315, ["Vanessa"]), (136385, ["Daniel"]), (136458, ["Hausprojekt"]), (136530, ["Daniel"]),
    (136541, ["Thieß"]), (136582, ["Hausprojekt"]), (136614, ["Daniel"]),
]

TANKEN = [("Daniel", "81,02"), ("Daniel", "81,79"), ("Daniel", "86,46"), ("Linette", "30,01"),
          ("Joana", "48"), ("Joana", "54"), ("Thieß", "50"), ("Daniel", "74,51"), ("Daniel", "94,35")]

FIXKOSTEN = [Fixkosten("Steuer", euro("42"), "Daniel", "2026-01", "2026-12"),
             Fixkosten("Versicherung", euro("577,68"), "Daniel", "2026-01", "2026-12")]

# Blatt "Abrechnung", Spalte L
EXCEL_ERGEBNIS = {
    "Linette": "-19,26", "Joana": "-34,415", "Maxim": "-13,975", "Paul": "-29,355", "Raimon": "-10,07",
    "Sona": "-29,46", "Daniel": "282,015", "Thieß": "-19,5", "Timo": "-10,07", "Vanessa": "-21,46",
    "Robin": "-15,34", "Max Dietrich": "-33,68", "Marcel": "-10,07", "Alessa": "-10,07",
    "Denja": "-15,34", "Robin Maßmann": "-10,07",
}


def abrechnung():
    fahrten = [Fahrt(date(2026, 8, 1), km, mit) for km, mit in FAHRTENBUCH]
    tankungen = [Tankung(date(2026, 8, 1), euro(b), wer) for wer, b in TANKEN]
    personen = [Person(n) for n in PERSONEN]
    return abrechnen(AUTO, fahrten, tankungen, FIXKOSTEN, [], personen, KATEGORIEN, "2026-07", "2026-09")


def test_kilometer_wie_in_der_excel():
    a = abrechnung()
    assert a.gesamt_km == 4697                                   # Zelle N25
    assert a.km["Daniel"] == Fraction(4895, 2)                   # 2447,5  (N9)
    assert a.km["Joana"] == Fraction(1199, 2)                    # 599,5   (N4)
    assert a.km["Hausprojekt"] == 764                            # N18
    assert a.kostenpool == euro("755,06")                        # O25
    assert a.verschleiss == euro("234,85")                       # D25


def test_jede_person_wie_in_der_excel_bis_auf_rundung():
    buch = Kassenbuch(personen=[Person(n) for n in PERSONEN], ausgaben=abrechnung().ausgaben)
    for n in PERSONEN:                                           # Hausprojekt: alle gleich
        buch.anteile.append(Anteil(n, "Hausprojekt", 100, "2026-01"))
    kontrolle(buch)
    stand = kontostaende(buch)
    for name, excel in EXCEL_ERGEBNIS.items():
        abweichung = abs(stand[name] - euro(excel, nur_cent=False))     # Excel-Werte haben teils 3 Stellen
        assert abweichung <= euro("0,03"), f"{name}: Programm {float(stand[name]):.4f}, Excel {excel}"
    assert sum(stand.values()) == 0                              # exakt, ohne Rundungsrest
