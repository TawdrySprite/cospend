"""
ui – Die Bedienoberfläche im Browser (seit v2.0 eine eigene Schicht).

    HIER: Oberfläche  ->  REST-API (api/)  ->  Logik (dienste.py)  ->  Datenzugriff (datenbank.py)

Die Oberfläche liest Formulare, schickt sie an die API und zeigt die Antworten (DTOs aus vertrag.py)
mit den HTML-Vorlagen in wg_kasse/templates an. Sie rechnet nichts, prüft nichts und kennt die
Datenbank nicht – sie spricht AUSSCHLIESSLICH über den ApiClient (ui/client.py) mit der API.
Ein Test (tests/test_architektur.py) passt auf, dass das so bleibt.
"""

import secrets
from datetime import date
from fractions import Fraction
from io import BytesIO

from flask import Flask, Response, flash, g, redirect, render_template, request, send_file, url_for
from markupsafe import Markup

from wg_kasse.anmeldung import Zugang
from wg_kasse.anzeige import anteil_text, anzeigen, prozent_text, zahl_kurz
from wg_kasse.ui.client import ApiClient, ApiFehler, pfad
from wg_kasse.ui.masken import (
    ALTE_ARTEN, ARTEN, AUTO_ARTEN, fahrten_spalten, fuer_wen_felder, tabellen_zeilen,
)
from wg_kasse.vertrag import (
    DIREKT_VOM_KONTO, KONTEN, SPENDENTOPF, AendernDTO, AlleVorschauDTO, AnteileDTO, AnteileSetzenDTO, AuswahlDTO,
    AutoVorschauDTO, BetragDTO, EinrichtungDTO, EndabrechnungDTO, FahrzeugAendernDTO, FahrzeugDetailDTO,
    FahrzeugEintragDTO,
    FahrzeugUebersichtDTO, GrundDTO, HakenDTO, KategorieAendernDTO, KontobuchDTO, MaskeDTO, MonatDTO,
    MonatsberichtDTO, NeuePersonDTO, NeuesFahrzeugDTO, PersonAendernDTO, PersonenDTO, ProtokollDTO, StartwerteDTO,
    StatistikDTO, StatusDTO, StornoAnlegenDTO, StornoVorschauDTO, TabellenEingabeDTO, UebersichtDTO, UebertragDTO,
    ZeitraumDTO,
)


def create_ui(api: ApiClient, zugang: Zugang | None = None, geheimnis: str | None = None) -> Flask:
    """Die Oberfläche. api: der Weg zur API; zugang: Login für den Browser (None = ohne, nur für Tests)."""
    app = Flask(__name__, template_folder="../templates")
    app.secret_key = geheimnis or secrets.token_hex(16)
    app.jinja_env.globals["DIREKT_VOM_KONTO"] = DIREKT_VOM_KONTO
    _filter(app)

    @app.before_request
    def anmelden():
        if zugang is not None and not zugang.passt(request.authorization):
            return Response("Bitte mit Benutzername und Passwort anmelden.", 401,
                            {"WWW-Authenticate": 'Basic realm="CoSpend", charset="UTF-8"'})

    @app.errorhandler(ApiFehler)
    def api_fehler(f):
        """Sicherheitsnetz: Lehnt die API etwas ab, das die Seite nicht selbst abfängt, erscheint statt
        "Internal Server Error" eine verständliche Seite mit dem Grund."""
        return render_template("fehler.html", text=str(f)), 404 if f.status == 404 else 409

    def status() -> StatusDTO:
        if "status" not in g:
            g.status = api.get("status", StatusDTO)
        return g.status

    def auswahl() -> AuswahlDTO:
        if "auswahl" not in g:
            g.auswahl = api.get("auswahl", AuswahlDTO)
        return g.auswahl

    def offener() -> str:
        return status().offener_monat

    def meldung(erledigt):
        if erledigt.text:
            flash(erledigt.text, "ok")

    def stornierte(dto) -> set[tuple[str, int]]:
        return {(s.tabelle, s.nr) for s in dto.stornierte}

    def datei(inhalt_name_typ, als_download=True):
        inhalt, name, typ = inhalt_name_typ
        return send_file(BytesIO(inhalt), as_attachment=als_download, download_name=name, mimetype=typ)

    # --- Menü ------------------------------------------------------------------------------
    # Seit v2.2 (Daniel, 03.12.2026): keine Einrichtung mehr – Startwerte und Personen unter Personen,
    # Kategorien unter Anteile, Fahrzeuge unter Auto, Datensicherung als „Backup“; Kontobuch eigener Punkt.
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

    # --- Übersicht, Abschluss, Sicherung -------------------------------------------------------
    @app.route("/")
    def uebersicht():
        if not status().eingerichtet:
            return redirect(url_for("personen"))
        u = api.get("uebersicht", UebersichtDTO)
        return render_template("uebersicht.html", personen=u.personen, letzter=u.letzter,
                               topf_vorher=u.topf_vorher, topf_jetzt=u.topf_jetzt, revolut=u.revolut,
                               kontrollfehler=u.kontrollfehler, anzahl=u.anzahl, arten=ARTEN,
                               auto_faellig=u.auto_faellig, endabrechnung_moeglich=u.endabrechnung_moeglich,
                               offene_haken=u.offene_haken, unterkonto_diff=u.unterkonto_diff)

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
        """Datensicherung (bis v2.1 in der Einrichtung)."""
        e = api.get("einrichtung", EinrichtungDTO)
        return render_template("backup.html", sicherungen=e.sicherungen, sicherungsordner=e.sicherungsordner,
                               db_pfad=e.db_pfad)

    @app.get("/einrichtung")
    def einrichtung():
        """Alte Adresse (bis v2.1): die Einrichtung ist auf Personen, Anteile, Auto und Backup verteilt."""
        return redirect(url_for("personen"))

    # --- Eingabemasken ------------------------------------------------------------------------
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

    # --- Anteile ----------------------------------------------------------------------------------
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
        """Kategorien anlegen und ändern (bis v2.1 in der Einrichtung, jetzt unten auf der Seite Anteile)."""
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

    # --- Personen (mit Startwerten und Kontrolle Startbestand – bis v2.1 in der Einrichtung) ---------
    @app.route("/personen", methods=["GET", "POST"])
    def personen():
        if request.method == "POST":
            f = request.form
            aktion, name = f["aktion"], f.get("name", "")
            try:
                if aktion == "start":
                    meldung(api.put("einrichtung/startwerte", StartwerteDTO(f["startmonat"], f.get("spendentopf") or "0")))
                elif aktion == "unterkonto_start":
                    meldung(api.put("einrichtung/unterkonto-start", BetragDTO(f.get("betrag") or "0")))
                elif aktion == "personen":                    # letzte Tabellenzeile „Hinzufügen“
                    namen, salden = f.getlist("name"), f.getlist("startsaldo")   # salden fehlen, wenn gesperrt
                    meldung(api.post("personen", [NeuePersonDTO(n, salden[i] if i < len(salden) else "")
                                                  for i, n in enumerate(namen) if n.strip()]))
                elif aktion == "auszug":
                    meldung(api.post(pfad("personen", name, "auszug"), MonatDTO(f["monat"])))
                elif aktion == "auszug_zurueck":
                    meldung(api.delete(pfad("personen", name, "auszug")))
                elif aktion == "endabrechnung":
                    meldung(api.post(pfad("personen", name, "endabrechnung"),
                                     EndabrechnungDTO(bool(f.get("auto_trotzdem")))))
                elif aktion == "einzug":
                    meldung(api.patch(pfad("personen", name), PersonAendernDTO(eingezogen=f["monat"])))
                elif aktion == "startsaldo":
                    meldung(api.patch(pfad("personen", name), PersonAendernDTO(startsaldo=f["startsaldo"] or "0")))
                elif aktion == "loeschen":
                    meldung(api.delete(pfad("personen", name)))
                elif aktion == "umbenennen":
                    meldung(api.patch(pfad("personen", name), PersonAendernDTO(neuer_name=f.get("neuer_name", ""))))
            except ApiFehler as fehler:
                flash(str(fehler), "fehler")
                if aktion == "personen":                       # Getipptes wieder in die Zeile
                    return redirect(url_for("personen", neu=f.get("name", ""), saldo=f.get("startsaldo", ""),
                                            _anchor="neueperson"))
            return redirect(url_for("personen"))
        e = api.get("einrichtung", EinrichtungDTO)
        if not e.startmonat:                                   # ganz am Anfang: nur die Startwerte
            return render_template("personen.html", startmonat=None, zeilen=[])
        p = api.get("personen", PersonenDTO)
        return render_template("personen.html", zeilen=p.personen, offen_ab=p.offen_ab,
                               auszugsmonate=p.auszugsmonate, einzugsmonate=p.einzugsmonate,
                               vor_erstem_abschluss=p.vor_erstem_abschluss,
                               startmonat=e.startmonat, spendentopf=e.spendentopf, abgeschlossen=e.abgeschlossen,
                               start_summe=e.start_summe, unterkonto_start=e.unterkonto_start,
                               neu_name=request.args.get("neu", ""), neu_saldo=request.args.get("saldo", ""))

    # --- Autoabrechnung ---------------------------------------------------------------------------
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
        """Fahrzeug anlegen (bis v2.1 in der Einrichtung). Eigene Adresse außerhalb von /auto/…,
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

    # --- Monatsbericht, Exporte, Teilen, Storno ----------------------------------------------------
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

    # --- Statistik, Kontobuch, Protokoll -----------------------------------------------------------
    @app.route("/statistik")
    def statistik():
        if not status().eingerichtet:
            return redirect(url_for("personen"))
        s = api.get("statistik", StatistikDTO)
        return render_template("statistik.html", anzeige=s.anzeige, offen_ab=s.offen_ab, bezug=s.bezug,
                               zeilen=s.zeilen, gesamt=s.gesamt, staende=s.staende, konten=s.konten,
                               pro_anteil=s.pro_anteil, alle_100=s.alle_100)

    @app.route("/kontobuch")
    def kontobuch():
        """Kontobuch je Revolut-Konto und Monat, mit Abhakliste zum Vergleich mit dem Kontoauszug."""
        if not status().eingerichtet:
            return redirect(url_for("personen"))
        k = api.get("kontobuch", KontobuchDTO, konto=request.args.get("konto", "haupt"),
                    monat=request.args.get("monat"))           # fehlt = offener Monat, "" = alle Monate
        return render_template("kontobuch.html", start=k.start, zeilen=k.zeilen, konto=k.konto, monat=k.monat,
                               monate=status().monate, konten={**KONTEN, "beide": "beide zusammen"},
                               startmonat=k.startmonat, soll=k.soll, ist=k.ist, offen=k.offen)

    @app.post("/kontobuch/haken")
    def kontobuch_haken():
        """Wird beim Anklicken eines Hakens im Hintergrund aufgerufen (ohne die Seite neu zu laden)."""
        try:
            api.put("kontobuch/haken", HakenDTO(request.form["konto"], request.form["tabelle"], int(request.form["nr"]),
                                                request.form.get("an") == "1"))
            return {"ok": True}
        except ApiFehler as f:
            return {"ok": False, "fehler": str(f)}, 409

    @app.post("/kontobuch/uebertrag")
    def uebertrag():
        zurueck = request.form.get("zurueck") or url_for("kontobuch", konto="spenden")
        try:
            meldung(api.post("uebertraege", UebertragDTO(
                datum=request.form.get("datum", ""), betrag=request.form.get("betrag", ""),
                richtung=request.form.get("richtung", "hin"), notiz=request.form.get("notiz", ""))))
        except ApiFehler as f:
            flash(f"Nicht gespeichert: {f}", "fehler")
        return redirect(zurueck)

    @app.post("/kontobuch/uebertrag/<int:nr>/loeschen")
    def uebertrag_loeschen(nr):
        try:
            meldung(api.delete(pfad("uebertraege", nr)))
        except ApiFehler as f:
            flash(str(f), "fehler")
        return redirect(request.form.get("zurueck") or url_for("kontobuch", konto="spenden"))

    @app.route("/protokoll")
    def protokoll():
        aktion, monat, suche = (request.args.get(k, "").strip() for k in ("aktion", "monat", "suche"))
        p = api.get("protokoll", ProtokollDTO, aktion=aktion, monat=monat, suche=suche)
        return render_template("protokoll.html", zeilen=p.zeilen, anzahl=p.anzahl, gesamt=p.gesamt,
                               aktionen=p.aktionen, monate=p.monate, aktion=aktion, monat=monat, suche=suche)

    return app


def _filter(app: Flask):
    """Jinja-Filter: wie Zahlen und Daten in den Seiten erscheinen (nur Anzeige, gerechnet wird nicht)."""
    app.jinja_env.filters["euro"] = lambda b: anzeigen(Fraction(b))

    def plusminus(b, leer=False):
        """Für Veränderungen: '+12,00 €' grün, '-12,00 €' rot, 0 neutral (oder leer)."""
        b = Fraction(b)
        if b == 0:
            return "" if leer else anzeigen(b)
        return Markup(f'<span class="{"plus" if b > 0 else "minus"}">{"+" if b > 0 else ""}{anzeigen(b)}</span>')
    app.jinja_env.filters["pm"] = plusminus
    app.jinja_env.filters["bruch_euro"] = lambda text: anzeigen(Fraction(text))
    app.jinja_env.filters["bruch_euro_zahl"] = Fraction                    # '1234/100' -> exakter Bruch (zum Summieren)
    app.jinja_env.filters["datum"] = lambda d: (date.fromisoformat(d) if isinstance(d, str) else d).strftime("%d.%m.%Y")
    app.jinja_env.filters["eingabe_betrag"] = lambda b: zahl_kurz(Fraction(b))   # 12,5 zum Bearbeiten (ohne Rundung)
    app.jinja_env.filters["km"] = lambda k: f"{float(k):.1f}".replace(".", ",").removesuffix(",0")
    app.jinja_env.filters["zahl"] = lambda f: zahl_kurz(Fraction(f))            # exakt: 10,5 statt 10.5
    app.jinja_env.filters["anteil_zahl"] = anteil_text                           # 96,7
    app.jinja_env.filters["prozent_genau"] = lambda p: "+" + prozent_text(p) if p is not None else ""
    app.jinja_env.filters["prozent"] = lambda p: "" if p is None else f"{float(p):+.0f} %".replace("-", "−")
