"""
kontobuch.py – Menü „Kontobuch“: Liste des Revolut-Kontos mit Abhakliste.
"""

from flask import Flask, redirect, render_template, request, url_for

from wg_kasse.ui.client import ApiClient, ApiFehler
from wg_kasse.ui.hilfen import status
from wg_kasse.vertrag import HakenDTO, KontobuchDTO


def routen(app: Flask):
    """Meldet die Seiten dieses Menüpunkts an (Endpunktname = Funktionsname, z. B. url_for("kontobuch"))."""
    api: ApiClient = app.config["API_CLIENT"]

    @app.route("/kontobuch")
    def kontobuch():
        """Kontobuch des Revolut-Kontos je Monat, mit Abhakliste zum Vergleich mit dem Kontoauszug."""
        if not status().eingerichtet:
            return redirect(url_for("personen"))
        k = api.get("kontobuch", KontobuchDTO, monat=request.args.get("monat"))   # fehlt = offener Monat, "" = alle
        return render_template("kontobuch.html", start=k.start, zeilen=k.zeilen, monat=k.monat,
                               monate=status().monate, startmonat=k.startmonat, stand=k.stand,
                               spendentopf=k.spendentopf)

    @app.post("/kontobuch/haken")
    def kontobuch_haken():
        """Wird beim Anklicken eines Hakens im Hintergrund aufgerufen (ohne die Seite neu zu laden)."""
        try:
            api.put("kontobuch/haken", HakenDTO(request.form["tabelle"], int(request.form["nr"]),
                                                request.form.get("an") == "1"))
            return {"ok": True}
        except ApiFehler as f:
            return {"ok": False, "fehler": str(f)}, 409
