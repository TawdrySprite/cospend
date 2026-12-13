"""
Unittests für die Logikschicht (dienste/) – ohne HTTP, ohne Oberfläche.
Die Rechenregeln selbst sind in test_logik/test_auto/test_datenbank geprüft; hier geht es um das,
was die Logikschicht dazu tut: Eingaben lesen, Zeilennummern, DTOs, Prüfungen.
"""

from fractions import Fraction

import pytest

from wg_kasse import datenbank as dbm
from wg_kasse import dienste as d
from wg_kasse.logik import Ausgabe, Einnahme, Fehler, Spende, Zahlung


@pytest.fixture
def db(tmp_path):
    verbindung = d.verbindung(str(tmp_path / "k.db"))
    d.einrichten(verbindung, "2027-01", "100")
    d.personen_anlegen(verbindung, [("Anna", "50"), ("Ben", "")])
    d.kategorien_anlegen(verbindung, ["Einkauf"])
    d.anteile_setzen(verbindung, "2027-01", {"Anna|Einkauf": "100", "Ben|Einkauf": "100"})
    yield verbindung
    verbindung.close()


@pytest.mark.parametrize("maske, zeile, typ", [
    ("ausgaben", {"wer": "Anna", "kategorie": "Einkauf", "betrag": "12,50"}, Ausgabe),
    ("geldeingaenge", {"datum": "3", "von": "anna", "betrag": "20"}, Zahlung),                # Groß/klein egal
    ("geldeingaenge", {"datum": "3", "von": "GmbH", "betrag": "20", "kategorie": "Einkauf"}, Einnahme),
    ("spendeneinnahmen", {"datum": "3", "betrag": "20"}, Spende),
    ("spendenausgaben", {"datum": "3", "wer": "Anna", "betrag": "5"}, Ausgabe),
    ("spendenausgaben", {"datum": "3", "wer": "direkt vom Revolut-Konto", "betrag": "5"}, Spende),
])
def test_zeile_wird_zur_richtigen_art(maske, zeile, typ):
    assert type(d.eintrag_bauen(maske, zeile, "2027-01", ["Anna"])) is typ


def test_spendenausgabe_einer_person_hat_tag_und_spendentopf():
    a = d.eintrag_bauen("spendenausgaben", {"datum": "3", "wer": "Anna", "betrag": "5"}, "2027-01", ["Anna"])
    assert a.datum.isoformat() == "2027-01-03" and d.nur_aus_spendentopf(dbm.teile_zu_json(a.teile))
    assert a.kategorie == d.OHNE_KATEGORIE


@pytest.mark.parametrize("maske, zeile, meldung", [
    ("ausgaben", {"wer": "Anna", "betrag": "5"}, "Kategorie"),
    ("ausgaben", {"wer": "direkt vom Revolut-Konto", "kategorie": "Einkauf", "betrag": "5"}, "Spendenausgaben"),
    ("spendenausgaben", {"wer": "Anna", "betrag": "5"}, "Tag"),                  # Tag immer Pflicht
    ("spendenausgaben", {"wer": "direkt vom Revolut-Konto", "betrag": "5"}, "Tag"),
    ("spendenausgaben", {"datum": "3", "wer": "Anna", "betrag": "-5"}, "ohne Minus"),
    ("spendeneinnahmen", {"betrag": "5"}, "Tag"),
    ("spendeneinnahmen", {"datum": "3", "betrag": "-5"}, "immer ein Plus"),
    ("geldeingaenge", {"datum": "3", "von": "", "betrag": "5"}, "Von wem"),
    ("geldeingaenge", {"datum": "3", "von": "", "betrag": "5", "spende": "ja"}, "Spendeneinnahmen"),
])
def test_falsche_zeilen(maske, zeile, meldung):
    with pytest.raises(Fehler, match=meldung):
        d.eintrag_bauen(maske, zeile, "2027-01", ["Anna"])


def test_unbekannte_maske():
    with pytest.raises(Fehler, match="Unbekannte Maske"):
        d.eintrag_bauen("quatsch", {"betrag": "1"}, "2027-01", [])


def test_eintragen_zeilennummern_mit_leeren_zeilen(db):
    zeilen = [{"wer": "", "betrag": ""}, {"wer": "Anna", "kategorie": "Einkauf", "betrag": "10"},
              {"wer": "Ben", "betrag": "3"}]
    with pytest.raises(d.StapelFehler) as f:
        d.eintragen(db, "ausgaben", "2027-01", zeilen)
    assert list(f.value.zeilen) == [2]
    assert d.maske(db, "ausgaben", "2027-01").eintraege == []


def test_eintragen_leer_und_abgeschlossen(db):
    with pytest.raises(Fehler, match="leer"):
        d.eintragen(db, "ausgaben", "2027-01", [{}, {"wer": " "}])
    d.monat_abschliessen(db, str(db_pfad(db)), "2027-01")
    with pytest.raises(Fehler, match="abgeschlossen"):
        d.eintragen(db, "ausgaben", "2027-01", [{"wer": "Anna", "kategorie": "Einkauf", "betrag": "1"}])


def db_pfad(db):
    return db.execute("PRAGMA database_list").fetchone()["file"]


def test_maske_neueste_oben_und_summe_exakt(db):
    d.eintragen(db, "ausgaben", "2027-01", [{"wer": "Anna", "kategorie": "Einkauf", "betrag": "10"}])
    d.eintragen(db, "ausgaben", "2027-01", [{"wer": "Ben", "kategorie": "Einkauf", "betrag": "0,01"}])
    m = d.maske(db, "ausgaben", None)
    assert [e.wer for e in m.eintraege] == ["Ben", "Anna"]
    assert m.summe == Fraction(1001, 100) and m.offen


def test_aendern_art_darf_nicht_wechseln(db):
    d.eintragen(db, "geldeingaenge", "2027-01", [{"datum": "3", "von": "Anna", "betrag": "20"}])
    nr = d.maske(db, "geldeingaenge", "2027-01").eintraege[0].id
    with pytest.raises(Fehler, match="Aus der Zahlung würde eine Einnahme"):
        d.eintrag_aendern(db, "geldeingaenge", "zahlungen", nr, "2027-01",
                          {"datum": "3", "von": "GmbH", "betrag": "20", "kategorie": "Einkauf"})


def test_anteile_falsche_felder_alle_auf_einmal(db):
    with pytest.raises(d.FehlerMitFeldern) as f:
        d.anteile_setzen(db, "2027-01", {"Anna|Einkauf": "x", "Ben|Einkauf": "101"})
    assert f.value.felder == ["Anna|Einkauf", "Ben|Einkauf"] and len(f.value.meldungen) == 2


def test_anteile_nur_aenderungen(db):
    assert d.anteile_setzen(db, "2027-01", {"Anna|Einkauf": "100", "Ben|Einkauf": "50"}).anzahl == 1
    assert d.anteile(db, "2027-01").aktuell == {"Einkauf": {"Anna": 100, "Ben": 50}}


def test_namen_ohne_schraegstrich(db):
    with pytest.raises(Fehler, match="Schrägstrich"):
        d.personen_anlegen(db, [("A/B", "")])
    with pytest.raises(Fehler, match="Schrägstrich"):
        d.person_aendern(db, "Anna", neuer_name="An/na")
    with pytest.raises(Fehler, match="Schrägstrich"):
        d.fahrzeug_anlegen(db, "VW/Bus", "1000")


def test_monat_pruefen():
    assert d.monat_pruefen("2027-12") == "2027-12"
    for falsch in ("2027-13", "27-01", "", "2027-1"):
        with pytest.raises(Fehler):
            d.monat_pruefen(falsch)


def test_protokoll_lesbar():
    assert d.protokoll_lesbar('{"betrag": "1234/100", "person": "Ben", "id": 3}') == "Betrag: 12,34 € · Person: Ben"
    assert d.protokoll_lesbar(None) == "" and d.protokoll_lesbar("kein json") == "kein json"


def test_uebersicht_dto(db):
    u = d.uebersicht(db)
    assert {p.name: p.jetzt for p in u.personen} == {"Anna": 50, "Ben": 0}
    assert u.revolut == 150 and u.kontrollfehler is None and u.anzahl == {m: 0 for m in d.MASKEN}
    assert d.MASKEN == ("ausgaben", "geldeingaenge", "spendeneinnahmen", "spendenausgaben")


def test_sicherung_neben_der_datenbank(db, tmp_path):
    e = d.sicherung_erstellen(db, str(tmp_path / "k.db"), "test")
    assert (tmp_path / "sicherungen" / e.datei).exists()


def test_status_nicht_eingerichtet(tmp_path):
    v = d.verbindung(str(tmp_path / "leer.db"))
    assert d.status(v).eingerichtet is False
    with pytest.raises(Fehler, match="nicht eingerichtet"):
        d.uebersicht(v)


def test_verbindung_aktualisiert_das_schema(tmp_path):
    v = d.verbindung(str(tmp_path / "neu.db"))
    assert dbm.einstellung(v, "startmonat") is None
    assert v.execute("SELECT COUNT(*) FROM schema_version").fetchone()[0] >= 4
