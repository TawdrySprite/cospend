"""
Macht Bildschirmfotos aller Seiten mit realistischen Testdaten (17 Personen, 9 Kategorien, 2 Autos).
Zum Prüfen der Übersichtlichkeit – kein automatischer Test.

Aufruf:   python tests\\browser\\bildschirmfotos.py
Ergebnis: ..\\Claude\\bildschirmfotos\\*.png  (neben dem Projektordner, also nicht in git; die Testdatenbank fotos.db liegt daneben,
          die echten Daten bleiben unberührt). Der Ordner wird bei jedem Aufruf GANZ GELEERT und neu
          gefüllt – Bilder von Seiten, die nicht mehr in der Liste stehen, verschwinden also.
"""

import os
import shutil
import sys
import threading
from datetime import date
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[2]))
if os.path.isdir(r"F:\playwright-browser"):            # Browser-Ablage auf dem Entwicklungsrechner
    os.environ.setdefault("PLAYWRIGHT_BROWSERS_PATH", r"F:\playwright-browser")

from playwright.sync_api import sync_playwright  # noqa: E402
from werkzeug.serving import make_server  # noqa: E402

from wg_kasse import datenbank as dbm  # noqa: E402
from wg_kasse.app import create_app  # noqa: E402
from wg_kasse.auto import Fahrt, Fahrzeug, Fixkosten, Tankung  # noqa: E402
from fractions import Fraction  # noqa: E402

from wg_kasse.logik import AusSpendentopf, Ausgabe, Einnahme, Spende, Teil, Zahlung, euro  # noqa: E402

ORDNER = Path(__file__).resolve().parents[3] / "Claude" / "bildschirmfotos"   # Hilfsordner NEBEN dem Projekt
NAMEN = ["Daniel", "Linette", "Sarah", "Timo", "Jonas", "Mira", "Paul", "Lena", "Felix", "Hanna",
         "Tom", "Greta", "Ole", "Nina", "Ben", "Clara", "Max"]
KATEGORIEN = ["Grundversorgung", "Vegan", "Hausprojekt", "Garten", "Hühner", "Katzen", "Internet",
              "Auto (Micra)", "Auto (Daniel)"]


def testdaten(pfad):
    db = dbm.oeffnen(pfad)
    dbm.einrichten(db, "2027-01", euro("412,30"))
    for i, n in enumerate(NAMEN):
        dbm.person_anlegen(db, n, euro(str((i * 37) % 120 - 60)))
    for k in KATEGORIEN:
        dbm.kategorie_anlegen(db, k)
    for i, n in enumerate(NAMEN):
        for j, k in enumerate(KATEGORIEN[:7]):
            dbm.anteil_setzen(db, n, k, 100 if (i + j) % 4 else 50, "2027-01")
    dbm.fahrzeug_anlegen(db, Fahrzeug("Micra", "Auto (Micra)", 84000))
    dbm.fahrzeug_anlegen(db, Fahrzeug("Daniels Auto", "Auto (Daniel)", 120000, "Daniel", euro("0,05")))
    for monat in ["2027-01", "2027-02"]:
        j, m = int(monat[:4]), int(monat[5:])
        dbm.stapel_eintragen(db, [Ausgabe(monat, euro(f"{40 + i * 13},{i * 7 % 100:02d}"), NAMEN[i % 17],
                                          KATEGORIEN[i % 7], kommentar=f"Einkauf {i}") for i in range(14)])
        dbm.stapel_eintragen(db, [Zahlung(NAMEN[i], date(j, m, 1 + i), euro("120")) for i in range(10)])
        dbm.stapel_eintragen(db, [Spende(date(j, m, 5), euro("25"), "", "Gäste"),
                                  Einnahme(date(j, m, 9), euro("80"), "Hausprojekt", "GmbH"),
                                  Ausgabe(monat, euro("18,90"), "Mira", dbm.OHNE_KATEGORIE,
                                          [Teil(AusSpendentopf(), prozent=Fraction(100))], "Blumen Nachbarin"),
                                  Spende(date(j, m, 12), euro("-40"), "", "Tierärztin", "Hühner")])
        for fz, start in (("Micra", 84000), ("Daniels Auto", 120000)):
            basis = start + (m - 1) * 400
            dbm.auto_stapel_eintragen(db, fz, [Fahrt(date(j, m, 1), basis + 80 * (k + 1), [NAMEN[k], "Hühner"][:1 + k % 2])
                                               for k in range(5)])
            dbm.tankung_eintragen(db, fz, Tankung(date(j, m, 1), euro("55,40"), NAMEN[m]))
        if monat == "2027-01":
            dbm.fixkosten_eintragen(db, "Micra", Fixkosten("Versicherung", euro("380"), "Sarah", "2027-01", "2027-12"))
            dbm.monat_abschliessen(db, monat)
    for z in dbm.kontobuch(db, "2027-02")[1][:6]:              # ein Teil schon abgehakt
        dbm.haken_setzen(db, z["tabelle"], z["nr"], True)
    db.close()


def main():
    if ORDNER.exists():
        shutil.rmtree(ORDNER)
    ORDNER.mkdir(parents=True)
    pfad = ORDNER / "fotos.db"
    testdaten(str(pfad))
    app = create_app(pfad)
    srv = make_server("127.0.0.1", 0, app, threaded=True)
    threading.Thread(target=srv.serve_forever, daemon=True).start()
    basis = f"http://127.0.0.1:{srv.server_port}"
    seiten = [("01_uebersicht", "/"), ("02_ausgaben", "/eintragen/ausgaben"), ("03_geldeingaenge", "/eintragen/geldeingaenge"),
              ("04_anteile", "/anteile"), ("05_personen", "/personen"), ("06_auto", "/auto"),
              ("07_auto_vorschau", "/auto?von=2027-01&bis=2027-03"),
              ("12b_kontobuch_alle_monate", "/kontobuch?monat="), ("08_micra", "/auto/Micra"),
              ("09_micra_abrechnung", "/auto/Micra?teil=abrechnung"), ("10_monate", "/monat?m=2027-01"),
              ("11_statistik", "/statistik"), ("12_kontobuch", "/kontobuch"), ("13_protokoll", "/protokoll"),
              ("14_backup", "/backup"), ("16_zum_teilen", "/teilen?m=2027-01"), ("15_ausgaben_jan_abgeschlossen", "/eintragen/ausgaben?monat=2027-01")]
    with sync_playwright() as p:
        b = p.chromium.launch()
        seite = b.new_page(viewport={"width": 1400, "height": 900}, locale="de-DE")
        for name, pfad_url in seiten:
            seite.goto(basis + pfad_url)
            seite.screenshot(path=str(ORDNER / f"{name}.png"), full_page=True)
            seite.screenshot(path=str(ORDNER / f"{name}_sichtbar.png"))           # nur der erste Bildschirm
            print(name, seite.evaluate("document.body.scrollHeight"), "px hoch")
        b.close()
    srv.shutdown()


if __name__ == "__main__":
    main()
