"""
hilfen.py – Kleine Hilfen, die viele Seiten brauchen. Die API-Verbindung steht in app.config["API_CLIENT"].
"""

from io import BytesIO

from flask import current_app, flash, g, send_file

from wg_kasse.vertrag import AuswahlDTO, StatusDTO


def status() -> StatusDTO:
    """Stand der Kasse (eingerichtet?, offener Monat, Fahrzeuge …) – einmal je Seitenaufruf geholt."""
    if "status" not in g:
        g.status = current_app.config["API_CLIENT"].get("status", StatusDTO)
    return g.status


def auswahl() -> AuswahlDTO:
    """Auswahllisten (Personen, Kategorien, Vorschläge „Von wem“) – einmal je Seitenaufruf geholt."""
    if "auswahl" not in g:
        g.auswahl = current_app.config["API_CLIENT"].get("auswahl", AuswahlDTO)
    return g.auswahl


def offener() -> str:
    return status().offener_monat


def meldung(erledigt):
    """Zeigt den Text einer erledigten Aktion oben auf der nächsten Seite (grün)."""
    if erledigt.text:
        flash(erledigt.text, "ok")


def stornierte(dto) -> set[tuple[str, int]]:
    return {(s.tabelle, s.nr) for s in dto.stornierte}


def datei(inhalt_name_typ, als_download=True):
    """Datei aus der API (Inhalt, Name, Typ) an den Browser schicken."""
    inhalt, name, typ = inhalt_name_typ
    return send_file(BytesIO(inhalt), as_attachment=als_download, download_name=name, mimetype=typ)
