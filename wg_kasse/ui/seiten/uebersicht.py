"""
uebersicht.py – Menü „Aktueller Monat“ (Stand, Abschluss) und „Backup“.
"""

from flask import flash, Flask, redirect, render_template, request, url_for

from wg_kasse.ui.client import ApiClient, ApiFehler, pfad
from wg_kasse.ui.hilfen import meldung, status
from wg_kasse.ui.masken import ARTEN
from wg_kasse.vertrag import EinrichtungDTO, UebersichtDTO


def routen(app: Flask):
    """Meldet die Seiten dieses Menüpunkts an (Endpunktname = Funktionsname, z. B. url_for("uebersicht"))."""
    api: ApiClient = app.config["API_CLIENT"]

    @app.route("/")
    def uebersicht():
        if not status().eingerichtet:
            return redirect(url_for("personen"))
        u = api.get("uebersicht", UebersichtDTO)
        return render_template("uebersicht.html", personen=u.personen, letzter=u.letzter,
                               topf_vorher=u.topf_vorher, topf_jetzt=u.topf_jetzt, revolut=u.revolut,
                               kontrollfehler=u.kontrollfehler, anzahl=u.anzahl, arten=ARTEN,
                               auto_faellig=u.auto_faellig, endabrechnung_moeglich=u.endabrechnung_moeglich,
                               offene_haken=u.offene_haken)

    @app.post("/abschliessen")
    def abschliessen():
        try:
            meldung(api.post(pfad("monate", request.form["monat"], "abschluss")))
        except ApiFehler as f:
            flash(str(f), "fehler")
        return redirect(url_for("uebersicht"))

    @app.post("/sicherung")
    def sicherung():
        meldung(api.post("sicherungen"))
        return redirect(url_for("backup"))

    @app.get("/backup")
    def backup():
        """Datensicherung."""
        e = api.get("einrichtung", EinrichtungDTO)
        return render_template("backup.html", sicherungen=e.sicherungen, sicherungsordner=e.sicherungsordner,
                               db_pfad=e.db_pfad)
