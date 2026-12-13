"""
berichte.py – Menü „Berichte“: Monatsberichte (mit Excel/PDF, Storno, Wieder-Öffnen), Zum Teilen, Statistik,
Protokoll.
"""

from flask import flash, Flask, redirect, render_template, request, url_for

from wg_kasse.ui.client import ApiClient, ApiFehler, pfad
from wg_kasse.ui.hilfen import datei, meldung, offener, status, stornierte
from wg_kasse.vertrag import (
    GrundDTO, MonatsberichtDTO, ProtokollDTO, SPENDENTOPF, StatistikDTO, StornoAnlegenDTO, StornoVorschauDTO,
)


def routen(app: Flask):
    """Meldet die Seiten dieses Menüpunkts an (Endpunktname = Funktionsname, z. B. url_for("monatsansicht"))."""
    api: ApiClient = app.config["API_CLIENT"]

    @app.route("/monat")
    def monatsansicht():
        if not status().eingerichtet:
            return redirect(url_for("personen"))
        b = api.get(pfad("monate", request.args.get("m") or offener()), MonatsberichtDTO)
        return render_template("monat.html", monat=b.monat, monate=status().monate, offen=b.offen, letzter=b.letzter,
                               personen=b.personen, vorher=b.vorher, nachher=b.nachher, details=b.details,
                               kategorien=b.kategorien, eintraege=b.eintraege, stornos=b.stornos,
                               stornierte=stornierte(b), kontoauszuege=b.kontoauszuege, SPENDENTOPF=SPENDENTOPF)

    def bericht_teile():
        return {k: "1" if k in request.args else None for k in ("details", "personen", "statistik")}

    @app.get("/monat/export")
    def monat_export():
        return datei(api.datei(pfad("monate", request.args.get("m") or offener(), "excel"), **bericht_teile()))

    @app.get("/monat/pdf")
    def monat_pdf():
        return datei(api.datei(pfad("monate", request.args.get("m") or offener(), "pdf"), **bericht_teile(),
                               vollstaendig="1" if "vollstaendig" in request.args else None))

    @app.get("/teilen")
    def teilen():
        if not status().eingerichtet:
            return redirect(url_for("personen"))
        monat = request.args.get("m") or status().letzter_abschluss or offener()
        return render_template("teilen.html", monat=monat, offen=monat >= offener(), monate=status().monate)

    @app.get("/teilen/<art>.png")
    def teilen_bild(art):
        monat = request.args.get("m") or status().letzter_abschluss or offener()
        try:
            return datei(api.datei(pfad("bilder", art), monat=monat), als_download="download" in request.args)
        except ApiFehler as f:
            if f.status == 404:
                return "Unbekanntes Bild", 404
            raise

    @app.get("/stornieren")
    def storno_vorschau():
        tabelle, nr = request.args["tabelle"], request.args["nr"]
        zurueck = request.args.get("zurueck") or url_for("monatsansicht")
        try:
            v = api.get("stornos/vorschau", StornoVorschauDTO, tabelle=tabelle, nr=nr)
        except ApiFehler as f:
            flash(str(f), "fehler")
            return redirect(zurueck)
        return render_template("storno.html", tabelle=v.tabelle, nr=v.nr, alt=v.alt, wirkung=v.wirkung,
                               zurueck=zurueck, SPENDENTOPF=SPENDENTOPF)

    @app.post("/stornieren")
    def stornieren():
        try:
            meldung(api.post("stornos", StornoAnlegenDTO(request.form["tabelle"], int(request.form["nr"]),
                                                         request.form.get("grund", ""))))
        except ApiFehler as f:
            flash(str(f), "fehler")
        return redirect(request.form.get("zurueck") or url_for("monatsansicht"))

    @app.post("/wieder-oeffnen")
    def wieder_oeffnen():
        try:
            meldung(api.post(pfad("monate", request.form["monat"], "wiedereroeffnung"),
                             GrundDTO(request.form.get("grund", ""))))
        except ApiFehler as f:
            flash(str(f), "fehler")
        return redirect(url_for("monatsansicht", m=request.form["monat"]))

    @app.route("/statistik")
    def statistik():
        if not status().eingerichtet:
            return redirect(url_for("personen"))
        s = api.get("statistik", StatistikDTO)
        return render_template("statistik.html", anzeige=s.anzeige, offen_ab=s.offen_ab, bezug=s.bezug,
                               zeilen=s.zeilen, gesamt=s.gesamt, staende=s.staende, konten=s.konten,
                               pro_anteil=s.pro_anteil, alle_100=s.alle_100)

    @app.route("/protokoll")
    def protokoll():
        aktion, monat, suche = (request.args.get(k, "").strip() for k in ("aktion", "monat", "suche"))
        p = api.get("protokoll", ProtokollDTO, aktion=aktion, monat=monat, suche=suche)
        return render_template("protokoll.html", zeilen=p.zeilen, anzahl=p.anzahl, gesamt=p.gesamt,
                               aktionen=p.aktionen, monate=p.monate, aktion=aktion, monat=monat, suche=suche)
