"""B06 – Sonderfälle in der Bedienung: besondere Zeichen in Namen, Seiten nach ungewöhnlichen Schritten."""

import pytest

from tests.browser.hilfen import buch, grunddaten
from wg_kasse import datenbank as dbm


@pytest.mark.parametrize("name", ["Jo'Anne", 'Max "Maxi" M.', "A&B <i>"])
def test_name_mit_sonderzeichen_rueckfrage_kommt(kasse, name):
    """BEFUND 7 (behoben): Bei Namen mit Apostroph fehlte die Rückfrage – der Knopf löschte sofort."""
    grunddaten(kasse.db_pfad)
    db = dbm.oeffnen(kasse.db_pfad)
    dbm.person_anlegen(db, name)
    kasse.goto(kasse.url_basis + "/personen")
    zeile = kasse.locator("#personen tbody tr").nth(3)
    assert name in zeile.inner_text()
    zeile.locator("summary:has-text('Bearbeiten…')").click()
    kasse.ablehnen = 1
    zeile.locator("button:has-text('Löschen')").click()
    kasse.wait_for_load_state("load")
    assert kasse.dialoge == [("confirm", f"{name} wirklich löschen?")]
    assert [p.name for p in buch(kasse.db_pfad).personen].count(name) == 1          # abgebrochen = bleibt
    kasse.ablehnen = 1
    zeile.locator("button:has-text('Auszug eintragen')").click()
    assert kasse.dialoge[-1] == ("confirm", f"Auszug für {name} eintragen?")
    assert buch(kasse.db_pfad).personen[3].ausgezogen is None


def test_name_mit_umlaut_und_leerzeichen(kasse):
    grunddaten(kasse.db_pfad)
    db = dbm.oeffnen(kasse.db_pfad)
    dbm.person_anlegen(db, "Jörg Müller")
    dbm.anteil_setzen(db, "Jörg Müller", "Einkauf", 100, "2027-01")
    kasse.goto(kasse.url_basis + "/eintragen/ausgaben")
    z = kasse.locator("#eingabe tbody tr").nth(0)
    z.locator("select[name=wer]").select_option("Jörg Müller")
    z.locator("select[name=kategorie]").select_option("Einkauf")
    z.locator("input[name=betrag]").fill("40")
    kasse.click("text=Alle eintragen")
    assert "1 Ausgaben gespeichert" in kasse.inner_text(".meldung.ok")
    kasse.goto(kasse.url_basis + "/anteile")
    assert kasse.input_value("input[name='Jörg Müller|Einkauf']") == "100"
