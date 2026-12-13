"""
anteile.py – Menü „Anteile“: Anteile setzen und zurücknehmen, Kategorien anlegen und ändern.
"""

from flask import flash, Flask, redirect, render_template, request, url_for

from wg_kasse.ui.client import ApiClient, ApiFehler, pfad
from wg_kasse.ui.hilfen import meldung, offener, status
from wg_kasse.vertrag import AnteileDTO, AnteileSetzenDTO, EinrichtungDTO, KategorieAendernDTO


def routen(app: Flask):
    """Meldet die Seiten dieses Menüpunkts an (Endpunktname = Funktionsname, z. B. url_for("anteile"))."""
    api: ApiClient = app.config["API_CLIENT"]

    @app.route("/anteile", methods=["GET", "POST"])
    def anteile():
        if not status().eingerichtet:
            return redirect(url_for("personen"))
        monat = request.values.get("monat") or offener()
        eingaben, fehlerfelder = {}, set()          # nach einem Fehler: das Getippte wieder anzeigen
        if request.method == "POST" and request.form.get("aktion") == "zuruecknehmen":
            try:
                meldung(api.delete("anteile", person=request.form["person"], kategorie=request.form["kategorie"],
                                   gueltig_ab=request.form["gueltig_ab"]))
            except ApiFehler as f:
                flash(str(f), "fehler")
            return redirect(url_for("anteile", monat=monat))
        if request.method == "POST":
            werte = {k: v for k, v in request.form.items() if "|" in k}
            try:
                meldung(api.put("anteile", AnteileSetzenDTO(monat, werte)))          # ganz oder gar nicht
                return redirect(url_for("anteile", monat=monat))
            except ApiFehler as f:
                for text in f.dto.meldungen or [str(f)]:
                    flash(text, "fehler")
                fehlerfelder = set(f.dto.felder)
                eingaben = {k: (v.strip() or "0") for k, v in werte.items()}
            flash("Es wurde nichts gespeichert. Deine Eingaben stehen noch in der Tabelle.", "fehler")
        a = api.get("anteile", AnteileDTO, monat=monat)
        return render_template("anteile.html", monat=a.monat, monate=a.monate, personen=a.personen,
                               kategorien=a.kategorien, aktuell=a.aktuell, eingaben=eingaben,
                               fehlerfelder=fehlerfelder, offene_aenderungen=a.offene_aenderungen,
                               kategorie_liste=api.get("einrichtung", EinrichtungDTO).kategorien)

    @app.post("/kategorien")
    def kategorien():
        """Kategorien anlegen und ändern (unten auf der Seite Anteile)."""
        f, aktion = request.form, request.form.get("aktion", "")
        try:
            if aktion == "kategorien":
                meldung(api.post("kategorien", f["kategorien"].splitlines()))
            elif aktion == "kategorie_aktiv":
                meldung(api.patch(pfad("kategorien", f["name"]), KategorieAendernDTO(aktiv=f["aktiv"] == "1")))
            elif aktion == "kategorie_fahrtenbuch":
                meldung(api.patch(pfad("kategorien", f["name"]),
                                  KategorieAendernDTO(fahrtenbuch=f["fahrtenbuch"] == "1")))
            elif aktion == "kategorie_umbenennen":
                meldung(api.patch(pfad("kategorien", f["name"]),
                                  KategorieAendernDTO(neuer_name=f.get("neuer_name", "").strip())))
        except ApiFehler as fehler:
            flash(str(fehler), "fehler")
        return redirect(url_for("anteile", offen="kategorien", _anchor="kategorien"))
