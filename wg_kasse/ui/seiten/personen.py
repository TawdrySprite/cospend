"""
personen.py – Menü „Personen“: Startwerte, Personen anlegen und bearbeiten, Auszug, Endabrechnung.
"""

from flask import flash, Flask, redirect, render_template, request, url_for

from wg_kasse.ui.client import ApiClient, ApiFehler, pfad
from wg_kasse.ui.hilfen import meldung
from wg_kasse.vertrag import (
    EinrichtungDTO, EndabrechnungDTO, MonatDTO, NeuePersonDTO, PersonAendernDTO, PersonenDTO, StartwerteDTO,
)


def routen(app: Flask):
    """Meldet die Seiten dieses Menüpunkts an (Endpunktname = Funktionsname, z. B. url_for("personen"))."""
    api: ApiClient = app.config["API_CLIENT"]

    @app.route("/personen", methods=["GET", "POST"])
    def personen():
        if request.method == "POST":
            f = request.form
            aktion, name = f["aktion"], f.get("name", "")
            try:
                if aktion == "start":
                    meldung(api.put("einrichtung/startwerte", StartwerteDTO(f["startmonat"], f.get("spendentopf") or "0")))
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
                               start_summe=e.start_summe,
                               neu_name=request.args.get("neu", ""), neu_saldo=request.args.get("saldo", ""))
