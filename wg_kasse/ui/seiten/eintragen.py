"""
eintragen.py – Menü „Eintragen“: die vier Eingabetabellen, Einträge ändern und löschen.
"""

from flask import flash, Flask, redirect, render_template, request, url_for

from wg_kasse.ui.client import ApiClient, ApiFehler, pfad
from wg_kasse.ui.hilfen import auswahl, meldung, offener, status, stornierte
from wg_kasse.ui.masken import ALTE_ARTEN, ARTEN, tabellen_zeilen
from wg_kasse.vertrag import AendernDTO, MaskeDTO, TabellenEingabeDTO


def routen(app: Flask):
    """Meldet die Seiten dieses Menüpunkts an (Endpunktname = Funktionsname, z. B. url_for("eintragen"))."""
    api: ApiClient = app.config["API_CLIENT"]

    @app.route("/eintragen/<art>", methods=["GET", "POST"])
    def eintragen(art):
        if art in ALTE_ARTEN:
            return redirect(url_for("eintragen", art=ALTE_ARTEN[art], **request.args))
        if art not in ARTEN or not status().eingerichtet:
            return redirect(url_for("uebersicht"))
        spalten = ARTEN[art]["spalten"]
        monat = request.values.get("monat") or offener()
        offen = monat >= offener()
        zeilen, fehler = [], {}

        if request.method == "POST" and offen:
            zeilen = tabellen_zeilen(request.form, spalten)
            try:
                erledigt = api.post(pfad("masken", art), TabellenEingabeDTO(monat, zeilen))
                flash(f"{erledigt.anzahl} {ARTEN[art]['titel']} gespeichert.", "ok")
                return redirect(url_for("eintragen", art=art, monat=monat, gespeichert=1))
            except ApiFehler as f:
                if not f.zeilen:
                    flash(str(f), "fehler")
                fehler = f.zeilen
            if fehler:
                flash(f"{len(fehler)} Zeile(n) mit Fehlern – es wurde nichts gespeichert. "
                      f"Deine Zeilen bleiben als Entwurf erhalten, auch wenn du die Seite verlässt.", "fehler")
                if any("Anteil" in text for text in fehler.values()):
                    flash("Tipp: Fehlende Anteile trägst du unter „Anteile“ (oben im Menü) ein.", "fehler")

        zeilen += [{} for _ in range(max(3, 10 - len(zeilen)))]          # leere Zeilen zum Weiterschreiben
        m = api.get(pfad("masken", art), MaskeDTO, monat=monat)
        return render_template("eingabe.html", art=art, titel=ARTEN[art]["titel"], spalten=spalten,
                               monat=m.monat, monate=status().monate_mit_naechstem, offen=m.offen,
                               zeilen=zeilen, fehler=fehler, gespeichert=m.eintraege, summe=m.summe,
                               stornierte=stornierte(m), geber=auswahl().geber_vorschlaege,
                               personen=auswahl().offene_personen, kategorien=auswahl().verteil_kategorien,
                               auto_kategorien=auswahl().fahrzeug_kategorien)    # nur für Spendenausgaben

    @app.post("/aendern/<art>/<int:nr>")
    def aendern(art, nr):
        if art not in ARTEN:
            return redirect(url_for("uebersicht"))
        monat = request.form["monat"]
        try:
            meldung(api.put(pfad("masken", art, request.form.get("tabelle") or "-", nr),
                            AendernDTO(monat, request.form.to_dict())))
        except ApiFehler as f:
            flash(f"Nicht geändert: {f}", "fehler")
        return redirect(url_for("eintragen", art=art, monat=monat))

    @app.post("/loeschen")
    def loeschen():
        try:
            meldung(api.delete(pfad("eintraege", request.form["tabelle"], int(request.form["nr"])),
                               grund=request.form.get("grund", "")))
        except ApiFehler as f:
            flash(str(f), "fehler")
        return redirect(request.form.get("zurueck") or url_for("uebersicht"))
