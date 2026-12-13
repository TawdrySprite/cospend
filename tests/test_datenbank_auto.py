"""
Beispiele für den Fahrzeug-Teil von datenbank.py.
"""

from datetime import date
from fractions import Fraction

import pytest

from wg_kasse import datenbank as dbm
from wg_kasse.auto import Fahrt, Fahrzeug, Fixkosten, SonstigeKosten, Tankung
from wg_kasse.logik import AusSpendentopf, Fehler, Teil, Zahlung, euro, kontostaende, kontrolle


@pytest.fixture
def db(tmp_path):
    """Kasse ab Januar 2027 mit Anna, Ben, Carla; Kategorien Hausprojekt und Auto (Micra); Micra ab 1000 km."""
    db = dbm.oeffnen(str(tmp_path / "kasse.db"))
    dbm.einrichten(db, "2027-01", euro("100"))
    for name in ["Anna", "Ben", "Carla"]:
        dbm.person_anlegen(db, name)
    dbm.kategorie_anlegen(db, "Hausprojekt")
    dbm.kategorie_anlegen(db, "Auto (Micra)")
    for name in ["Anna", "Ben", "Carla"]:
        dbm.anteil_setzen(db, name, "Hausprojekt", 100, "2027-01")
    dbm.fahrzeug_anlegen(db, Fahrzeug("Micra", "Auto (Micra)", km_start=1000))
    return db


def test_quartal_abrechnen_und_buchen(db):
    dbm.fahrt_eintragen(db, "Micra", Fahrt(date(2027, 1, 5), 1060, ["Anna"]))
    dbm.fahrt_eintragen(db, "Micra", Fahrt(date(2027, 2, 9), 1100, ["Ben"]))
    dbm.tankung_eintragen(db, "Micra", Tankung(date(2027, 2, 10), euro("100"), "Anna"))
    dbm.fixkosten_eintragen(db, "Micra", Fixkosten("Versicherung", euro("120"), "Ben", "2027-01", "2027-12"))
    dbm.monat_abschliessen(db, "2027-01")             # Januar-Fahrten zählen trotzdem mit
    dbm.monat_abschliessen(db, "2027-02")
    dbm.auto_abrechnen(db, "Micra", "2027-01", "2027-03")
    stand = kontostaende(dbm.laden(db))
    # Kosten 100 + 30 (3/12 Versicherung) = 130, Anna 60 % = 78, Ben 40 % = 52
    assert stand["Anna"] == euro("22")                 # +100 − 78
    assert stand["Ben"] == euro("-22")                 # +30 − 52
    assert all(a.monat == "2027-03" for a in dbm.laden(db).ausgaben)
    kontrolle(dbm.laden(db))


def test_sonstige_kosten_werden_gespeichert_und_nach_km_verteilt(db):
    dbm.fahrt_eintragen(db, "Micra", Fahrt(date(2027, 1, 5), 1100, ["Anna"]))
    reifen = SonstigeKosten(date(2027, 3, 1), euro("200"), "Carla", "Reifen")
    dbm.sonstige_kosten_eintragen(db, "Micra", reifen)
    assert dbm.auto_daten(db, "Micra")[4][0] == reifen
    dbm.auto_abrechnen(db, "Micra", "2027-01", "2027-03")
    stand = kontostaende(dbm.laden(db))
    assert stand["Anna"] == euro("-200")                 # nur Anna ist gefahren
    assert stand["Carla"] == euro("200")


def test_abgerechneter_zeitraum_ist_gesperrt(db):
    dbm.fahrt_eintragen(db, "Micra", Fahrt(date(2027, 1, 5), 1100, ["Anna"]))
    dbm.auto_abrechnen(db, "Micra", "2027-01", "2027-03")
    with pytest.raises(Fehler, match="abgerechnet"):
        dbm.fahrt_eintragen(db, "Micra", Fahrt(date(2027, 3, 20), 1150, ["Ben"]))
    with pytest.raises(Fehler, match="abgerechnet"):
        dbm.tankung_eintragen(db, "Micra", Tankung(date(2027, 2, 1), euro("50"), "Ben"))
    dbm.fahrt_eintragen(db, "Micra", Fahrt(date(2027, 4, 2), 1150, ["Ben"]))     # neues Quartal geht


def test_zeitraeume_luecken_los(db):
    dbm.fahrt_eintragen(db, "Micra", Fahrt(date(2027, 1, 5), 1100, ["Anna"]))
    dbm.auto_abrechnen(db, "Micra", "2027-01", "2027-03")
    with pytest.raises(Fehler, match="2027-04"):
        dbm.auto_abrechnen(db, "Micra", "2027-05", "2027-07")


def test_fahrten_muessen_der_reihe_nach_kommen(db):
    dbm.fahrt_eintragen(db, "Micra", Fahrt(date(2027, 1, 5), 1100, ["Anna"]))
    with pytest.raises(Fehler):
        dbm.fahrt_eintragen(db, "Micra", Fahrt(date(2027, 1, 6), 1050, ["Ben"]))
    with pytest.raises(Fehler, match="weder Person noch Kategorie"):
        dbm.fahrt_eintragen(db, "Micra", Fahrt(date(2027, 1, 7), 1200, ["Hausprojket"]))


def test_abrechnung_aufheben_und_neu(db):
    dbm.fahrt_eintragen(db, "Micra", Fahrt(date(2027, 1, 5), 1100, ["Anna"]))
    dbm.tankung_eintragen(db, "Micra", Tankung(date(2027, 1, 6), euro("40"), "Ben"))
    dbm.auto_abrechnen(db, "Micra", "2027-01", "2027-03")
    nr = db.execute("SELECT id FROM ausgaben").fetchone()["id"]
    with pytest.raises(Fehler, match="Autoabrechnung"):
        dbm.eintrag_loeschen(db, "ausgaben", nr, "einzeln löschen geht nicht")
    dbm.auto_abrechnung_aufheben(db, "Micra", "Tankung vergessen")
    assert dbm.laden(db).ausgaben == []
    dbm.tankung_eintragen(db, "Micra", Tankung(date(2027, 2, 6), euro("20"), "Ben"))
    dbm.auto_abrechnen(db, "Micra", "2027-01", "2027-03")
    assert kontostaende(dbm.laden(db))["Ben"] == euro("60")


# Carla fährt im Januar 300 km und zieht im Februar aus. Versicherung 120 €/Jahr (bezahlt von Ben).

def test_weg_c_normal_quartalsende_abwarten(db):
    dbm.fixkosten_eintragen(db, "Micra", Fixkosten("Versicherung", euro("120"), "Ben", "2027-01", "2027-12"))
    dbm.fahrt_eintragen(db, "Micra", Fahrt(date(2027, 1, 5), 1300, ["Carla"]))
    dbm.person_auszug(db, "Carla", "2027-02")
    dbm.monat_abschliessen(db, "2027-01")
    dbm.monat_abschliessen(db, "2027-02")
    with pytest.raises(Fehler, match="nicht abgerechnete Fahrten"):
        dbm.person_endabrechnung(db, "Carla")                    # Hinweis: Auto noch offen
    dbm.fahrt_eintragen(db, "Micra", Fahrt(date(2027, 3, 5), 1400, ["Anna"]))
    dbm.auto_abrechnen(db, "Micra", "2027-01", "2027-03")         # ganz normal Ende März
    # Q1-Versicherung 30 €, Carla 300 km / Anna 100 km -> Carla 22,50, Anna 7,50
    assert kontostaende(dbm.laden(db))["Carla"] == euro("-22,50")
    dbm.zahlung_eintragen(db, Zahlung("Carla", date(2027, 3, 28), euro("22,50"), "Nachzahlung Auto"))
    dbm.person_endabrechnung(db, "Carla")                        # jetzt ohne Hinweis
    assert dbm.laden(db).personen[2].endabgerechnet == "2027-03"


def test_weg_b_zwischenabrechnung(db):
    dbm.fixkosten_eintragen(db, "Micra", Fixkosten("Versicherung", euro("120"), "Ben", "2027-01", "2027-12"))
    dbm.fahrt_eintragen(db, "Micra", Fahrt(date(2027, 1, 5), 1300, ["Carla"]))
    dbm.person_auszug(db, "Carla", "2027-02")
    dbm.auto_abrechnen(db, "Micra", "2027-01", "2027-02")         # Zwischenabrechnung
    assert kontostaende(dbm.laden(db))["Carla"] == euro("-20")   # nur 2/12 Versicherung
    dbm.zahlung_eintragen(db, Zahlung("Carla", date(2027, 2, 27), euro("20"), "Ausgleich Auszug"))
    dbm.monat_abschliessen(db, "2027-01")
    dbm.monat_abschliessen(db, "2027-02")
    dbm.person_endabrechnung(db, "Carla")
    dbm.fahrt_eintragen(db, "Micra", Fahrt(date(2027, 3, 5), 1400, ["Anna"]))
    dbm.auto_abrechnen(db, "Micra", "2027-03", "2027-03")         # März: 1/12 an Anna
    assert kontostaende(dbm.laden(db))["Anna"] == euro("-10")


def test_weg_a_hinweis_bewusst_uebergehen(db):
    dbm.fahrt_eintragen(db, "Micra", Fahrt(date(2027, 1, 5), 1005, ["Carla"]))
    dbm.person_auszug(db, "Carla", "2027-01")
    dbm.monat_abschliessen(db, "2027-01")
    dbm.person_endabrechnung(db, "Carla", auto_trotzdem=True)
    dbm.fahrt_eintragen(db, "Micra", Fahrt(date(2027, 2, 5), 1100, ["Anna"]))
    dbm.tankung_eintragen(db, "Micra", Tankung(date(2027, 2, 6), euro("50"), "Ben"))
    dbm.auto_abrechnen(db, "Micra", "2027-01", "2027-03")
    stand = kontostaende(dbm.laden(db))
    assert stand["Carla"] == 0                                   # Konto bleibt geschlossen
    assert stand["Anna"] == euro("-50")                          # trägt Carlas 5 km mit


def test_alle_fahrzeuge_ganz_oder_gar_nicht(db):
    dbm.kategorie_anlegen(db, "Auto (Bus)")
    dbm.fahrzeug_anlegen(db, Fahrzeug("Bus", "Auto (Bus)", km_start=5000))
    dbm.fahrt_eintragen(db, "Micra", Fahrt(date(2027, 1, 1), 1100, ["Anna"]))
    dbm.tankung_eintragen(db, "Micra", Tankung(date(2027, 1, 1), euro("30"), "Ben"))
    dbm.tankung_eintragen(db, "Bus", Tankung(date(2027, 1, 1), euro("40"), "Ben"))   # Bus: Tanken, aber keine Fahrt
    with pytest.raises(Fehler, match="Bus"):
        dbm.auto_abrechnen_mehrere(db, ["Micra", "Bus"], "2027-01", "2027-03")
    assert dbm.letzte_autoabrechnung(db, "Micra") is None                # auch Micra nicht gebucht
    dbm.fahrt_eintragen(db, "Bus", Fahrt(date(2027, 1, 1), 5100, ["Carla"]))
    dbm.auto_abrechnen_mehrere(db, ["Micra", "Bus"], "2027-01", "2027-03")
    stand = kontostaende(dbm.laden(db))
    assert stand["Anna"] == euro("-30") and stand["Carla"] == euro("-40") and stand["Ben"] == euro("70")


def test_buchungsmonat_muss_offen_sein(db):
    dbm.fahrt_eintragen(db, "Micra", Fahrt(date(2027, 1, 5), 1100, ["Anna"]))
    dbm.monat_abschliessen(db, "2027-01")
    with pytest.raises(Fehler, match="abgeschlossen"):
        dbm.auto_abrechnen(db, "Micra", "2027-01", "2027-01")
