"""
menue.py – Das Menü oben auf jeder Seite (Hauptleiste und Unterleiste) und welcher Punkt gerade aktiv ist.
"""

from flask import Flask, request, url_for

from wg_kasse.ui.hilfen import status
from wg_kasse.ui.masken import ARTEN


def menue_einrichten(app: Flask):
    # Keine eigene Einrichtung: Startwerte und Personen unter Personen, Kategorien unter Anteile,
    # Fahrzeuge unter Auto, Datensicherung als „Backup“; Kontobuch ist ein eigener Punkt.
    # Gruppen mit nur einer Seite haben keine Unterleiste.
    MENUE = [
        ("Aktueller Monat", [("Aktueller Monat", "uebersicht", {})]),
        ("Eintragen", [(a["titel"], "eintragen", {"art": k}) for k, a in ARTEN.items()]),
        ("Auto", "FAHRZEUGE"),          # wird je Seitenaufruf gefüllt: je Fahrzeug + gemeinsame Abrechnung + Neues
        ("Personen & Anteile", [("Personen", "personen", {}), ("Anteile", "anteile", {})]),
        ("Kontobuch", [("Kontobuch", "kontobuch", {})]),
        ("Berichte", [("Monatsberichte", "monatsansicht", {}), ("Zum Teilen", "teilen", {}),
                      ("Statistik", "statistik", {}), ("Protokoll", "protokoll", {})]),
        ("Backup", [("Backup", "backup", {})]),
    ]
    ZUGEHOERIG = {"storno_vorschau": "monatsansicht"}       # Seiten ohne eigenen Menüpunkt

    @app.context_processor
    def fuer_alle_seiten():
        endpunkt = ZUGEHOERIG.get(request.endpoint, request.endpoint)
        angaben = request.view_args or {}

        def ist_aktiv(e, zusatz):            # gleicher Endpunkt und gleiche Angaben (z. B. art=ausgaben, name=Micra)
            return e == endpunkt and all(angaben.get(k) == v for k, v in zusatz.items())
        st = status()
        menue = []
        for titel, seiten in MENUE:
            if seiten == "FAHRZEUGE":
                seiten = ([(n, "fahrzeug", {"name": n}) for n in st.fahrzeuge]
                          + [("Gemeinsame Abrechnung", "fahrzeuge", {}), ("+ Neues Fahrzeug", "fahrzeug_neu", {})])
            menue.append({"titel": titel, "aktiv": any(ist_aktiv(e, z) for _, e, z in seiten),
                          "url": url_for(seiten[0][1], **seiten[0][2]),
                          "seiten": [{"titel": t, "url": url_for(e, **z), "aktiv": ist_aktiv(e, z)}
                                     for t, e, z in seiten]})
        return {"eingerichtet": st.eingerichtet, "menue": menue, "offener_monat": st.offener_monat}
