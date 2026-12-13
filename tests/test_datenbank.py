"""
Beispiele für den Datenzugriff (datenbank/).

'tmp_path' ist ein leerer Ordner, den pytest für jeden Test neu anlegt und danach wegräumt.
So arbeitet jeder Test mit einer frischen, eigenen Datenbank-Datei.
"""

from datetime import date
from fractions import Fraction

import pytest

from wg_kasse import datenbank as dbm
from wg_kasse.logik import (
    SPENDENTOPF, AusSpendentopf, Ausgabe, Einnahme, Fehler, NachGewichten, NachSchluessel,
    Spende, Teil, Zahlung, euro, kontostaende, kontrolle,
)


@pytest.fixture
def db(tmp_path):
    """Eine eingerichtete Kasse: Start Januar 2027, Spendentopf 100 €,
    Anna (Startsaldo 50 €), Ben, Carla; Kategorien Einkauf und Hausprojekt, alle Anteil 100."""
    db = dbm.oeffnen(str(tmp_path / "kasse.db"))
    dbm.einrichten(db, "2027-01", euro("100"))
    dbm.person_anlegen(db, "Anna", startsaldo=euro("50"))
    dbm.person_anlegen(db, "Ben")
    dbm.person_anlegen(db, "Carla")
    for kategorie in ["Einkauf", "Hausprojekt"]:
        dbm.kategorie_anlegen(db, kategorie)
        for name in ["Anna", "Ben", "Carla"]:
            dbm.anteil_setzen(db, name, kategorie, 100, "2027-01")
    return db


# --- Speichern und wieder laden ----------------------------------------------

def test_daten_ueberleben_das_schliessen_der_datei(tmp_path, db):
    dbm.ausgabe_eintragen(db, Ausgabe("2027-01", euro("30"), "Anna", "Einkauf"))
    db.close()
    wieder = dbm.oeffnen(str(tmp_path / "kasse.db"))
    stand = kontostaende(dbm.laden(wieder))
    assert stand["Anna"] == euro("70")                   # 50 Start + 30 − 10
    assert stand["Ben"] == euro("-10")
    assert stand[SPENDENTOPF] == euro("100")


def test_teile_werden_exakt_gespeichert(db):
    teile = [Teil(NachGewichten({"Anna": Fraction(3000), "Ben": Fraction(1000)}), prozent=Fraction(50)),
             Teil(AusSpendentopf(), prozent=Fraction(25)),
             Teil(NachSchluessel("Hausprojekt"), betrag=euro("100"))]
    dbm.ausgabe_eintragen(db, Ausgabe("2027-01", euro("400"), "Ben", "Hausprojekt", teile, "Reifen"))
    geladen = dbm.laden(db).ausgaben[0]
    assert geladen.teile == teile
    assert geladen.kommentar == "Reifen"


def test_alle_eintragsarten_und_kontrolle(db):
    dbm.ausgabe_eintragen(db, Ausgabe("2027-01", euro("33,33"), "Anna", "Einkauf"))
    dbm.einnahme_eintragen(db, Einnahme(date(2027, 1, 9), euro("20"), "Hausprojekt", von="GmbH"))
    dbm.zahlung_eintragen(db, Zahlung("Carla", date(2027, 1, 2), euro("60"), "Vorauszahlung"))
    dbm.spende_eintragen(db, Spende(date(2027, 1, 4), euro("5")))
    # Revolut: 50 (Anna Start) + 100 (Spendentopf) + 20 + 60 + 5 = 235
    assert kontrolle(dbm.laden(db)) == euro("235")


# --- Fehler werden beim Eintragen erkannt ------------------------------------

def test_tippfehler_im_namen_wird_abgelehnt(db):
    with pytest.raises(Fehler):
        dbm.ausgabe_eintragen(db, Ausgabe("2027-01", euro("10"), "Anan", "Einkauf"))
    with pytest.raises(Fehler):
        dbm.zahlung_eintragen(db, Zahlung("Bne", date(2027, 1, 3), euro("10")))


def test_unbekannte_oder_inaktive_kategorie_wird_abgelehnt(db):
    with pytest.raises(Fehler, match="Unbekannte Kategorie"):
        dbm.ausgabe_eintragen(db, Ausgabe("2027-01", euro("10"), "Anna", "Einkaufen"))
    dbm.kategorie_aktiv_setzen(db, "Einkauf", False)
    with pytest.raises(Fehler, match="inaktiv"):
        dbm.ausgabe_eintragen(db, Ausgabe("2027-01", euro("10"), "Anna", "Einkauf"))


def test_falsche_teile_werden_sofort_gemeldet_und_nicht_gespeichert(db):
    with pytest.raises(Fehler, match="Teile ergeben"):
        dbm.ausgabe_eintragen(db, Ausgabe("2027-01", euro("100"), "Anna", "Einkauf",
                                          [Teil(AusSpendentopf(), prozent=Fraction(90))]))
    assert dbm.laden(db).ausgaben == []


def test_anteil_ueber_100_wird_abgelehnt(db):
    with pytest.raises(Fehler):
        dbm.anteil_setzen(db, "Anna", "Einkauf", 150, "2027-02")


# --- Personen korrigieren ------------------------------------------------------

def test_startsaldo_korrigieren_nur_vor_dem_ersten_abschluss(db):
    dbm.person_startsaldo_aendern(db, "Anna", euro("55"))
    assert dbm.laden(db).personen[0].startsaldo == euro("55")
    dbm.monat_abschliessen(db, "2027-01")
    with pytest.raises(Fehler, match="ersten Monatsabschluss"):
        dbm.person_startsaldo_aendern(db, "Anna", euro("60"))


def test_person_loeschen_nur_wenn_unbenutzt(db):
    dbm.person_anlegen(db, "Dorra")                                    # Tippfehler
    dbm.person_loeschen(db, "Dorra")
    assert [p.name for p in dbm.laden(db).personen] == ["Anna", "Ben", "Carla"]
    dbm.ausgabe_eintragen(db, Ausgabe("2027-01", euro("30"), "Anna", "Einkauf"))
    with pytest.raises(Fehler, match="Buchungen"):
        dbm.person_loeschen(db, "Ben")                                 # trägt einen Anteil


def test_auszug_zuruecknehmen(db):
    dbm.person_auszug(db, "Carla", "2027-01")
    dbm.person_auszug_zuruecknehmen(db, "Carla")
    assert dbm.laden(db).personen[2].ausgezogen is None
    dbm.person_auszug(db, "Carla", "2027-01")
    dbm.monat_abschliessen(db, "2027-01")
    dbm.monat_abschliessen(db, "2027-02")                              # Februar ohne Carla abgeschlossen
    with pytest.raises(Fehler, match="schon ein Monat abgeschlossen"):
        dbm.person_auszug_zuruecknehmen(db, "Carla")


# --- Mehrere Zeilen auf einmal (Eingabetabelle) --------------------------------

def test_stapel_ganz_oder_gar_nicht(db):
    zeilen = [Ausgabe("2027-01", euro("30"), "Anna", "Einkauf"),
              Ausgabe("2027-01", euro("12"), "Anan", "Einkauf"),          # Tippfehler
              Zahlung("Ben", date(2027, 1, 3), euro("50")),
              Ausgabe("2027-01", euro("0"), "Ben", "Einkauf")]            # Betrag 0
    with pytest.raises(dbm.StapelFehler) as info:
        dbm.stapel_eintragen(db, zeilen)
    assert set(info.value.zeilen) == {1, 3}                            # Zeile 2 und 4 (gezählt ab 0)
    assert dbm.laden(db).ausgaben == [] and dbm.laden(db).zahlungen == []   # nichts gespeichert
    del zeilen[3], zeilen[1]
    assert len(dbm.stapel_eintragen(db, zeilen)) == 2


# --- Monatsabschluss ---------------------------------------------------------

def test_abgeschlossener_monat_ist_gesperrt(db):
    dbm.ausgabe_eintragen(db, Ausgabe("2027-01", euro("30"), "Anna", "Einkauf"))
    dbm.monat_abschliessen(db, "2027-01")
    assert dbm.offener_monat(db) == "2027-02"
    with pytest.raises(Fehler, match="abgeschlossen"):
        dbm.ausgabe_eintragen(db, Ausgabe("2027-01", euro("5"), "Ben", "Einkauf"))
    with pytest.raises(Fehler, match="abgeschlossen"):
        dbm.anteil_setzen(db, "Anna", "Einkauf", 50, "2027-01")     # nicht rückwirkend
    with pytest.raises(Fehler, match="abgeschlossen"):
        dbm.eintrag_loeschen(db, "ausgaben", 1, "Versehen")
    dbm.anteil_setzen(db, "Anna", "Einkauf", 50, "2027-02")         # ab Februar geht es


def test_monate_nur_der_reihe_nach_abschliessen(db):
    with pytest.raises(Fehler, match="2027-01"):
        dbm.monat_abschliessen(db, "2027-02")


def test_wieder_oeffnen_nur_mit_grund(db):
    dbm.monat_abschliessen(db, "2027-01")
    with pytest.raises(Fehler, match="Grund"):
        dbm.monat_wieder_oeffnen(db, "2027-01", "")
    dbm.monat_wieder_oeffnen(db, "2027-01", "Kassenbon vergessen")
    dbm.ausgabe_eintragen(db, Ausgabe("2027-01", euro("5"), "Ben", "Einkauf"))   # jetzt wieder möglich


def test_startsaldo_nur_bei_der_einrichtung(db):
    dbm.monat_abschliessen(db, "2027-01")
    with pytest.raises(Fehler, match="Startsaldo"):
        dbm.person_anlegen(db, "Dora", startsaldo=euro("10"))
    dbm.person_anlegen(db, "Dora")                                    # ohne Startsaldo geht es
    assert dbm.laden(db).personen[-1].eingezogen == "2027-02"


# --- Auszug mit Rundungsausgleich --------------------------------------------

def test_auszug_mit_rest_unter_einem_cent(db):
    # 100 € auf drei Personen: Carla trägt 33,333… € und überweist 33,34 €.
    dbm.ausgabe_eintragen(db, Ausgabe("2027-01", euro("100"), "Anna", "Einkauf"))
    dbm.zahlung_eintragen(db, Zahlung("Carla", date(2027, 1, 20), euro("33,34"), "Ausgleich Auszug"))
    rest = euro("33,34") - Fraction(100, 3)                           # 0,00666… €
    dbm.person_auszug(db, "Carla", "2027-01")
    dbm.monat_abschliessen(db, "2027-01")
    dbm.person_endabrechnung(db, "Carla")                             # im Februar
    stand = kontostaende(dbm.laden(db))
    assert stand["Carla"] == 0                                        # genau null
    assert stand[SPENDENTOPF] == euro("100") + rest                   # Spendentopf bekommt den Rest
    kontrolle(dbm.laden(db))                                          # Rechnung geht weiter exakt auf


def test_endabrechnung_mit_offenem_betrag_wird_abgelehnt(db):
    dbm.ausgabe_eintragen(db, Ausgabe("2027-01", euro("30"), "Anna", "Einkauf"))
    dbm.person_auszug(db, "Ben", "2027-01")                            # Auszug geht auch mit Schulden
    dbm.monat_abschliessen(db, "2027-01")
    with pytest.raises(Fehler, match="offen"):
        dbm.person_endabrechnung(db, "Ben")                            # Ben steht bei −10 €


def test_endabrechnung_nur_nach_auszug(db):
    with pytest.raises(Fehler, match="nicht ausgezogen"):
        dbm.person_endabrechnung(db, "Ben")


def test_ausgezogene_person_zaehlt_ab_folgemonat_nicht_mehr(db):
    dbm.person_auszug(db, "Carla", "2027-01")
    dbm.ausgabe_eintragen(db, Ausgabe("2027-02", euro("30"), "Anna", "Einkauf"))
    stand = kontostaende(dbm.laden(db))
    assert stand["Carla"] == 0
    assert stand["Ben"] == euro("-15")


def test_endabrechnung_erst_nach_abschluss_des_auszugsmonats(db):
    dbm.person_auszug(db, "Carla", "2027-01")
    with pytest.raises(Fehler, match="Auszugsmonat"):
        dbm.person_endabrechnung(db, "Carla")                          # Januar noch offen


def test_auf_geschlossenes_konto_wird_nichts_gebucht(db):
    dbm.person_auszug(db, "Carla", "2027-01")
    dbm.monat_abschliessen(db, "2027-01")
    dbm.person_endabrechnung(db, "Carla")
    with pytest.raises(Fehler, match="geschlossen"):
        dbm.zahlung_eintragen(db, Zahlung("Carla", date(2027, 2, 20), euro("5")))
    with pytest.raises(Fehler, match="geschlossen"):
        dbm.ausgabe_eintragen(db, Ausgabe("2027-02", euro("5"), "Carla", "Einkauf"))
    with pytest.raises(Fehler, match="geschlossene Konto"):              # auch nicht über km-Gewichte
        dbm.ausgabe_eintragen(db, Ausgabe("2027-02", euro("10"), "Anna", "Einkauf",
                                          [Teil(NachGewichten({"Anna": 1, "Carla": 1}), prozent=Fraction(100))]))


# --- Bearbeiten im offenen Monat --------------------------------------------------

def test_eintrag_aendern_im_offenen_monat(db):
    nr = dbm.ausgabe_eintragen(db, Ausgabe("2027-01", euro("300"), "Anna", "Einkauf", kommentar="Markt"))
    dbm.eintrag_aendern(db, "ausgaben", nr, Ausgabe("2027-01", euro("30"), "Anna", "Einkauf", kommentar="Markt"))
    assert kontostaende(dbm.laden(db))["Anna"] == euro("70")          # 50 + 30 − 10
    assert dbm.protokoll(db)[-1]["aktion"] == "geändert"
    with pytest.raises(Fehler, match="Unbekannte Kategorie"):           # wird geprüft wie ein neuer Eintrag
        dbm.eintrag_aendern(db, "ausgaben", nr, Ausgabe("2027-01", euro("30"), "Anna", "Einkaufen"))
    assert dbm.laden(db).ausgaben[0].betrag == euro("30")             # unverändert geblieben


def test_aendern_und_loeschen_ohne_grund_aber_nicht_im_abgeschlossenen_monat(db):
    nr = dbm.zahlung_eintragen(db, Zahlung("Ben", date(2027, 1, 3), euro("50")))
    dbm.eintrag_loeschen(db, "zahlungen", nr, "")                       # ohne Grund
    nr = dbm.zahlung_eintragen(db, Zahlung("Ben", date(2027, 1, 3), euro("50")))
    dbm.monat_abschliessen(db, "2027-01")
    with pytest.raises(Fehler, match="abgeschlossen"):
        dbm.eintrag_aendern(db, "zahlungen", nr, Zahlung("Ben", date(2027, 1, 3), euro("60")))


# --- Stornieren ------------------------------------------------------------------

def test_storno_aus_abgeschlossenem_monat(db):
    nr = dbm.ausgabe_eintragen(db, Ausgabe("2027-01", euro("30"), "Anna", "Einkauf"))
    znr = dbm.zahlung_eintragen(db, Zahlung("Ben", date(2027, 1, 3), euro("50")))
    with pytest.raises(Fehler, match="löschen statt stornieren"):
        dbm.storno_eintragen(db, "ausgaben", nr, "falsch")             # Januar noch offen
    dbm.monat_abschliessen(db, "2027-01")
    dbm.anteil_setzen(db, "Anna", "Einkauf", 0, "2027-02")             # spätere Änderung stört nicht
    dbm.storno_eintragen(db, "ausgaben", nr, "falscher Betrag")
    dbm.storno_eintragen(db, "zahlungen", znr, "war von Carla")
    stand = kontostaende(dbm.laden(db))
    assert stand["Anna"] == euro("50")                                  # nur noch der Startsaldo
    assert stand["Ben"] == 0
    assert kontrolle(dbm.laden(db)) == euro("150")                      # 50 + 100, Zahlung heraus
    with pytest.raises(Fehler, match="bereits storniert"):
        dbm.storno_eintragen(db, "ausgaben", nr, "nochmal")
    start, zeilen = dbm.kontobuch(db)
    assert zeilen[-1]["art"] == "Storno" and zeilen[-1]["saldo"] == euro("150")
    dbm.monat_abschliessen(db, "2027-02")                               # Kontrolle geht auf


def test_storno_vorschau_speichert_nichts(db):
    nr = dbm.ausgabe_eintragen(db, Ausgabe("2027-01", euro("30"), "Anna", "Einkauf"))
    dbm.monat_abschliessen(db, "2027-01")
    alt, wirkung = dbm.storno_vorschau(db, "ausgaben", nr)
    assert wirkung == {"Anna": euro("-20"), "Ben": euro("10"), "Carla": euro("10")}
    assert dbm.stornierte(db) == set()                                   # nichts gespeichert


def test_sicherung(db, tmp_path):
    dbm.ausgabe_eintragen(db, Ausgabe("2027-01", euro("30"), "Anna", "Einkauf"))
    pfad = dbm.sicherung_erstellen(db, str(tmp_path / "sicherungen"), "test")
    kopie = dbm.oeffnen(pfad)
    assert kontostaende(dbm.laden(kopie)) == kontostaende(dbm.laden(db))


def test_storno_kann_im_offenen_monat_zurueckgenommen_werden(db):
    nr = dbm.ausgabe_eintragen(db, Ausgabe("2027-01", euro("30"), "Anna", "Einkauf"))
    dbm.monat_abschliessen(db, "2027-01")
    snr = dbm.storno_eintragen(db, "ausgaben", nr, "versehentlich")
    dbm.eintrag_loeschen(db, "stornos", snr, "Storno war ein Versehen")
    assert kontostaende(dbm.laden(db))["Anna"] == euro("70")


# --- Protokoll -----------------------------------------------------------------

def test_jede_aenderung_steht_im_protokoll(db):
    nr = dbm.ausgabe_eintragen(db, Ausgabe("2027-01", euro("30"), "Anna", "Einkauf", kommentar="Markt"))
    dbm.eintrag_loeschen(db, "ausgaben", nr, "doppelt eingetragen")
    letzte = dbm.protokoll(db)[-1]
    assert letzte["aktion"] == "gelöscht"
    assert letzte["grund"] == "doppelt eingetragen"
    assert "Markt" in letzte["alt"]                                   # alter Inhalt bleibt erhalten
