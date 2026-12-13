"""
auto.py – Menü „Auto“: Fahrzeugseiten (Fahrtenbuch, Tanken, Fixkosten, Sonstige, Abrechnung),
gemeinsame Abrechnung, neues Fahrzeug.
"""

from flask import flash, Flask, redirect, render_template, request, url_for

from wg_kasse.ui.client import ApiClient, ApiFehler, pfad
from wg_kasse.ui.hilfen import auswahl, datei, meldung, offener, status
from wg_kasse.ui.masken import AUTO_ARTEN, fahrten_spalten, fuer_wen_felder, tabellen_zeilen
from wg_kasse.vertrag import (
    AlleVorschauDTO, AutoVorschauDTO, FahrzeugAendernDTO, FahrzeugDetailDTO, FahrzeugEintragDTO,
    FahrzeugUebersichtDTO, NeuesFahrzeugDTO, TabellenEingabeDTO, ZeitraumDTO,
)


def routen(app: Flask):
    """Meldet die Seiten dieses Menüpunkts an (Endpunktname = Funktionsname, z. B. url_for("fahrzeuge"))."""
    api: ApiClient = app.config["API_CLIENT"]

    @app.get("/auto")
    def fahrzeuge():
        """Gemeinsame Abrechnung aller Fahrzeuge."""
        if not status().eingerichtet:
            return redirect(url_for("personen"))
        liste = api.get("fahrzeuge", list[FahrzeugUebersichtDTO])
        # gemeinsamer Vorschlag: der früheste offene Beginn aller Fahrzeuge
        vorschlag = min(((f.vorschlag_von, f.vorschlag_bis) for f in liste), default=(offener(),) * 2)
        von = request.args.get("von") or vorschlag[0]
        bis = request.args.get("bis") or vorschlag[1]
        ergebnisse, fehler, gesamt = {}, {}, {}
        if request.args.get("von") and liste:
            v = api.get("autoabrechnung/vorschau", AlleVorschauDTO, von=von, bis=bis)
            ergebnisse, fehler, gesamt = v.ergebnisse, v.fehler, v.gesamt
        return render_template("auto.html", fahrzeuge=liste, von=von, bis=bis,
                               ergebnisse=ergebnisse, fehler=fehler, gesamt=gesamt)

    @app.post("/auto/abrechnen")
    def alle_abrechnen():
        try:
            meldung(api.post("autoabrechnung", ZeitraumDTO(request.form["von"], request.form["bis"])))
        except ApiFehler as f:
            flash(f"Nichts gebucht: {f}", "fehler")
        return redirect(url_for("fahrzeuge"))

    @app.get("/auto/export")
    def alle_export():
        von, bis = request.args["von"], request.args["bis"]
        try:
            return datei(api.datei("autoabrechnung/export", von=von, bis=bis, format=request.args.get("format")))
        except ApiFehler as f:
            flash(str(f), "fehler")
            return redirect(url_for("fahrzeuge", von=von, bis=bis))

    @app.route("/auto/<name>", methods=["GET", "POST"])
    def fahrzeug(name):
        if not status().eingerichtet:
            return redirect(url_for("personen"))
        teil = request.values.get("teil", "fahrten")
        if request.method == "GET" and request.args.get("von") and request.args.get("bis"):
            teil = "abrechnung"                            # Adresse mit Zeitraum = Abrechnung zeigen
        if teil not in AUTO_ARTEN and teil != "abrechnung":
            teil = "fahrten"
        try:
            detail = api.get(pfad("fahrzeuge", name), FahrzeugDetailDTO)
        except ApiFehler as f:
            flash(str(f), "fehler")
            return redirect(url_for("fahrzeuge"))
        spalten = AUTO_ARTEN[teil]["spalten"] if teil in AUTO_ARTEN else []
        if teil == "fahrten" and request.method == "POST":         # so viele "Für wen"-Spalten wie abgeschickt
            spalten = fahrten_spalten(len(fuer_wen_felder(request.form)))
        zeilen, fehler = [], {}

        if request.method == "POST" and teil in AUTO_ARTEN:
            zeilen = tabellen_zeilen(request.form, spalten)
            try:
                erledigt = api.post(pfad("fahrzeuge", name, "eintraege", teil),
                                    TabellenEingabeDTO(request.form.get("eintragsmonat", ""), zeilen))
                flash(f"{erledigt.anzahl} Einträge gespeichert ({AUTO_ARTEN[teil]['titel']}).", "ok")
                return redirect(url_for("fahrzeug", name=name, teil=teil, gespeichert=1,
                                        eintragsmonat=request.form.get("eintragsmonat") or None))
            except ApiFehler as f:
                fehler = f.zeilen
            if fehler:
                flash(f"{len(fehler)} Zeile(n) mit Fehlern – es wurde nichts gespeichert. "
                      f"Deine Zeilen bleiben als Entwurf erhalten.", "fehler")
        zeilen += [{} for _ in range(max(3, 8 - len(zeilen)))]

        # Vorschau der Abrechnung (nur Ansicht, nichts wird gespeichert). Auf dem Reiter "Abrechnung"
        # wird sie für den vorgeschlagenen Zeitraum sofort gezeigt.
        vorschau, vorschau_fehler = None, None
        von, bis = request.args.get("von"), request.args.get("bis")
        if teil == "abrechnung" and not (von and bis):
            von, bis = detail.vorschlag_von, detail.vorschlag_bis
        if von and bis:
            try:
                vorschau = api.get(pfad("fahrzeuge", name, "vorschau"), AutoVorschauDTO, von=von, bis=bis)
            except ApiFehler as f:
                vorschau_fehler = str(f)
        if detail.fahrtenbuch_fehler:
            flash(f"Fahrtenbuch: {detail.fahrtenbuch_fehler}", "fehler")
        return render_template(
            "fahrzeug.html", fz=detail.fz, teil=teil, arten=AUTO_ARTEN, spalten=spalten, zeilen=zeilen, fehler=fehler,
            reiter=[(k, a["titel"]) for k, a in AUTO_ARTEN.items()] + [("abrechnung", "Abrechnung")],
            gespeichert=(api.get(pfad("fahrzeuge", name, "eintraege", teil), list[FahrzeugEintragDTO])
                         if teil in AUTO_ARTEN else []),
            letzter_km=detail.letzter_km, abgerechnet_bis=detail.abgerechnet_bis, abrechnungen=detail.abrechnungen,
            vorschlag_von=von or detail.vorschlag_von, vorschlag_bis=bis or detail.vorschlag_bis,
            vorschau=vorschau, vorschau_fehler=vorschau_fehler,
            eintragsmonat=request.values.get("eintragsmonat") or offener(),
            personen=auswahl().offene_personen,
            kategorien=auswahl().fahrtenbuch_kategorien)          # nur die mit Haken „im Fahrtenbuch“

    @app.route("/neues-fahrzeug", methods=["GET", "POST"])
    def fahrzeug_neu():
        """Fahrzeug anlegen. Eigene Adresse außerhalb von /auto/…,
        damit kein Fahrzeugname mit ihr verwechselt werden kann."""
        if not status().eingerichtet:
            return redirect(url_for("personen"))
        f = request.form
        if request.method == "POST":
            try:
                meldung(api.post("fahrzeuge", NeuesFahrzeugDTO(
                    name=f.get("name", ""), km_start=f.get("km_start", ""), kategorie=f.get("kategorie", ""),
                    halter=f.get("halter", ""), verschleiss=f.get("verschleiss", ""))))
                return redirect(url_for("fahrzeug", name=f.get("name", "").strip()))
            except ApiFehler as fehler:
                flash(str(fehler), "fehler")
        return render_template("fahrzeug_neu.html", werte=f, offene_personen=auswahl().offene_personen)

    @app.post("/auto/<name>/bearbeiten")
    def fahrzeug_bearbeiten(name):
        f = request.form
        try:
            if f.get("aktion") == "loeschen":
                meldung(api.delete(pfad("fahrzeuge", name)))
                return redirect(url_for("fahrzeuge"))
            meldung(api.patch(pfad("fahrzeuge", name), FahrzeugAendernDTO(
                name=f.get("neuer_name", ""), km_start=f.get("km_start", ""),
                halter=f.get("halter", ""), verschleiss=f.get("verschleiss", ""))))
            name = f.get("neuer_name", "").strip()
        except ApiFehler as fehler:
            flash(str(fehler), "fehler")
        return redirect(url_for("fahrzeug", name=name, teil=f.get("teil") or None))

    @app.post("/auto/<name>/loeschen")
    def fahrzeug_loeschen(name):
        try:
            meldung(api.delete(pfad("fahrzeuge", name, "eintraege", request.form["tabelle"], int(request.form["nr"]))))
        except ApiFehler as f:
            flash(str(f), "fehler")
        return redirect(url_for("fahrzeug", name=name, teil=request.form.get("teil", "fahrten")))

    @app.post("/auto/<name>/abrechnen")
    def fahrzeug_abrechnen(name):
        try:
            meldung(api.post(pfad("fahrzeuge", name, "abrechnungen"), ZeitraumDTO(request.form["von"], request.form["bis"])))
        except ApiFehler as f:
            flash(str(f), "fehler")
        return redirect(url_for("fahrzeug", name=name, teil="abrechnung"))

    @app.get("/auto/<name>/export")
    def fahrzeug_export(name):
        try:
            return datei(api.datei(pfad("fahrzeuge", name, "export"), von=request.args["von"],
                                   bis=request.args["bis"], format=request.args.get("format")))
        except ApiFehler as f:
            flash(str(f), "fehler")
            return redirect(url_for("fahrzeug", name=name, teil="abrechnung"))

    @app.post("/auto/<name>/aufheben")
    def fahrzeug_aufheben(name):
        try:
            meldung(api.delete(pfad("fahrzeuge", name, "abrechnungen", "letzte"), grund=request.form.get("grund", "")))
        except ApiFehler as f:
            flash(str(f), "fehler")
        return redirect(url_for("fahrzeug", name=name, teil="abrechnung"))
