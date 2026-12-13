"""
fahrzeuge.py – Fahrzeuge, Fahrtenbuch, Tankungen, Fix- und sonstige Kosten, Autoabrechnung.

Sperr-Regel für Fahrzeugdaten: Was in einem bereits abgerechneten Zeitraum liegt, kann nicht mehr
geändert werden. (Nicht der Monatsabschluss zählt hier, sondern die Autoabrechnung – Fahrten vom
Januar dürfen also im März noch nachgetragen werden.)
"""

import json
from datetime import date, datetime
from fractions import Fraction

from wg_kasse import auto
from wg_kasse.auto import Fahrt, Fahrzeug, Fixkosten, SonstigeKosten, Tankung
from wg_kasse.logik import alle_posten, Fehler, kontostaende, OHNE_KATEGORIE
from wg_kasse.anzeige import anzeigen
from wg_kasse.monate import monat_von, naechster_monat
from wg_kasse.datenbank.basis import offener_monat, _protokoll, pruefe_offen, schreiben, _zeile
from wg_kasse.datenbank.laden import laden
from wg_kasse.datenbank.pruefen import (
    _kategorie_name_frei_pruefen, _kategorie_namen_ersetzen, _kategorie_pruefen, _person,
    _pruefe_geschlossene_konten, _pruefe_konto_offen,
)
from wg_kasse.datenbank.eintraege import _ausgabe_speichern, StapelFehler


def fahrzeug_anlegen(db, fz: Fahrzeug):
    """Legt ein Fahrzeug an. Gibt es seine Kategorie (z. B. „Auto (Micra)“) noch nicht, wird sie gleich mit
    angelegt. Eine vorhandene Kategorie geht nur, wenn sie noch nirgends benutzt wird – sonst würden
    schon eingetragene Ausgaben plötzlich als Autokosten gelten."""
    if not fz.name.strip() or not fz.kategorie.strip():
        raise Fehler("Bitte Name und Kategorie des Fahrzeugs angeben.")
    if fz.verschleiss_pro_km and not fz.halter:
        raise Fehler("Eine Verschleißpauschale braucht einen Halter.")
    if db.execute("SELECT 1 FROM fahrzeuge WHERE name = ?", (fz.name,)).fetchone():
        raise Fehler(f"Das Fahrzeug '{fz.name}' gibt es schon.")
    anderes = db.execute("SELECT name FROM fahrzeuge WHERE kategorie = ?", (fz.kategorie,)).fetchone()
    if anderes:
        raise Fehler(f"Die Kategorie '{fz.kategorie}' gehört schon zum Fahrzeug {anderes['name']}.")
    if fz.kategorie == OHNE_KATEGORIE:
        raise Fehler(f"'{fz.kategorie}' ist als Kategorie nicht erlaubt.")
    neue_kategorie = db.execute("SELECT 1 FROM kategorien WHERE name = ?", (fz.kategorie,)).fetchone() is None
    if not neue_kategorie:
        _kategorie_pruefen(db, fz.kategorie)
        benutzt = (db.execute("SELECT COUNT(*) FROM ausgaben WHERE kategorie = ?", (fz.kategorie,)).fetchone()[0]
                   + db.execute("SELECT COUNT(*) FROM einnahmen WHERE kategorie = ?", (fz.kategorie,)).fetchone()[0]
                   + db.execute("SELECT COUNT(*) FROM anteile WHERE kategorie = ? AND wert > 0",
                                (fz.kategorie,)).fetchone()[0])
        if benutzt:
            raise Fehler(f"Die Kategorie '{fz.kategorie}' wird schon für Ausgaben, Einnahmen oder Anteile benutzt. "
                         f"Bitte eine eigene Kategorie nehmen, z. B. „Auto ({fz.name})“.")
    with schreiben(db):
        if neue_kategorie:
            db.execute("INSERT INTO kategorien (name, aktiv) VALUES (?, 1)", (fz.kategorie,))
            _protokoll(db, "Kategorie angelegt", fz.kategorie, grund=f"für Fahrzeug {fz.name}")
        db.execute("INSERT INTO fahrzeuge (name, kategorie, km_start, halter, verschleiss_pro_km) VALUES (?, ?, ?, ?, ?)",
                   (fz.name, fz.kategorie, fz.km_start, fz.halter,
                    None if fz.verschleiss_pro_km is None else str(Fraction(fz.verschleiss_pro_km))))
        _protokoll(db, "Fahrzeug angelegt", fz.name,
                   neu={"kategorie": fz.kategorie, "km_start": fz.km_start, "halter": fz.halter,
                        "verschleiss_pro_km": None if fz.verschleiss_pro_km is None else str(fz.verschleiss_pro_km)})


def fahrzeug_entfernen(db, name: str):
    """Löscht ein Fahrzeug – nur solange dazu noch nichts eingetragen ist (wie bei Personen).
    Seine Kategorie bleibt (sie ist dann eine normale Kategorie und kann unter Anteile → Kategorien inaktiv gesetzt werden)."""
    if db.execute("SELECT 1 FROM fahrzeuge WHERE name = ?", (name,)).fetchone() is None:
        raise Fehler(f"Unbekanntes Fahrzeug '{name}'.")
    if not fahrzeug_loeschbar(db, name):
        raise Fehler(f"{name} hat schon Einträge und kann nicht mehr gelöscht werden.")
    with schreiben(db):
        db.execute("DELETE FROM fahrzeuge WHERE name = ?", (name,))
        _protokoll(db, "Fahrzeug gelöscht", name)


FAHRZEUG_TABELLEN = ("fahrten", "tankungen", "fixkosten", "sonstige_fahrzeugkosten", "auto_abrechnungen")


def fahrzeug_aendern(db, alt: str, neu: Fahrzeug) -> list[str]:
    """Ändert Name, Halter, Verschleißpauschale oder km-Stand zu Beginn eines Fahrzeugs – alles zusammen
    ganz oder gar nicht. 'neu' enthält die gewünschten Werte (die Kategorie in 'neu' wird nicht beachtet).
    Regeln:
      - Name: ändert sich in allen Fahrten, Tankungen, Kosten und Abrechnungen des Fahrzeugs. Heißt die
        Kategorie genau „Auto (alter Name)“, wird sie zu „Auto (neuer Name)“ (wenn es die noch nicht gibt).
        Texte schon gebuchter Ausgaben („Micra: Tanken …“) bleiben, wie sie waren.
      - Halter / Verschleiß: gelten ab der nächsten Abrechnung (für ihren ganzen Zeitraum); gebuchte
        Abrechnungen ändern sich nicht. Verschleiß geht nur mit Halter, Halter muss ein offenes Konto haben.
      - km-Stand zu Beginn: nur, solange es keine Fahrt gibt.
    Probe: Kein Kontostand darf sich ändern. Rückgabe: Liste der Änderungen (für die Meldung)."""
    z = db.execute("SELECT * FROM fahrzeuge WHERE name = ?", (alt,)).fetchone()
    if z is None:
        raise Fehler(f"Unbekanntes Fahrzeug '{alt}'.")
    name = neu.name.strip()
    verschleiss_alt = Fraction(z["verschleiss_pro_km"]) if z["verschleiss_pro_km"] else None
    verschleiss_neu = Fraction(neu.verschleiss_pro_km) if neu.verschleiss_pro_km else None
    halter_neu = neu.halter or None
    aenderungen, alt_werte, neu_werte = [], {}, {}

    if not name:
        raise Fehler("Das Fahrzeug braucht einen Namen.")
    if name != alt:
        if db.execute("SELECT 1 FROM fahrzeuge WHERE name = ?", (name,)).fetchone():
            raise Fehler(f"Das Fahrzeug '{name}' gibt es schon.")
        aenderungen.append(f"Name {alt} → {name}")
        alt_werte["name"], neu_werte["name"] = alt, name
    if halter_neu != z["halter"]:
        if halter_neu is not None:
            _person(db, halter_neu)
            _pruefe_konto_offen(db, halter_neu)
        aenderungen.append(f"Halter {z['halter'] or 'keiner'} → {halter_neu or 'keiner'}")
        alt_werte["halter"], neu_werte["halter"] = z["halter"], halter_neu
    if verschleiss_neu != verschleiss_alt:
        if verschleiss_neu is not None and verschleiss_neu < 0:
            raise Fehler("Die Verschleißpauschale kann nicht negativ sein.")
        aenderungen.append(f"Verschleiß {anzeigen(verschleiss_alt) if verschleiss_alt else 'keiner'} → "
                           f"{anzeigen(verschleiss_neu) if verschleiss_neu else 'keiner'} je km")
        alt_werte["verschleiss_pro_km"] = str(verschleiss_alt) if verschleiss_alt else None
        neu_werte["verschleiss_pro_km"] = str(verschleiss_neu) if verschleiss_neu else None
    if verschleiss_neu and not halter_neu:
        raise Fehler("Eine Verschleißpauschale braucht einen Halter.")
    if neu.km_start != z["km_start"]:
        if db.execute("SELECT 1 FROM fahrten WHERE fahrzeug = ?", (alt,)).fetchone():
            raise Fehler("Den km-Stand zu Beginn kann man nur ändern, solange noch keine Fahrt eingetragen ist.")
        if neu.km_start < 0:
            raise Fehler("Der km-Stand kann nicht negativ sein.")
        aenderungen.append(f"km-Stand zu Beginn {z['km_start']} → {neu.km_start}")
        alt_werte["km_start"], neu_werte["km_start"] = z["km_start"], neu.km_start

    # Kategorie wandert mit, wenn sie genau „Auto (alter Name)“ heißt und „Auto (neuer Name)“ frei ist
    kategorie_neu = None
    if name != alt and z["kategorie"] == f"Auto ({alt})":
        try:
            _kategorie_name_frei_pruefen(db, f"Auto ({name})")
            kategorie_neu = f"Auto ({name})"
            aenderungen.append(f"Kategorie {z['kategorie']} → {kategorie_neu}")
        except Fehler:
            aenderungen.append(f"Kategorie bleibt {z['kategorie']} (Auto ({name}) gibt es schon)")
    if not alt_werte:
        raise Fehler("Es wurde nichts geändert.")

    vorher = kontostaende(laden(db))
    with schreiben(db):
        db.execute("PRAGMA defer_foreign_keys = ON")       # REFERENCES erst beim Speichern prüfen (wie beim Umbenennen)
        db.execute("UPDATE fahrzeuge SET name = ?, halter = ?, verschleiss_pro_km = ?, km_start = ? WHERE name = ?",
                   (name, halter_neu, str(verschleiss_neu) if verschleiss_neu else None,
                    neu.km_start, alt))
        if name != alt:
            for tabelle in FAHRZEUG_TABELLEN:
                db.execute(f"UPDATE {tabelle} SET fahrzeug = ? WHERE fahrzeug = ?", (name, alt))
        if kategorie_neu:
            _kategorie_namen_ersetzen(db, z["kategorie"], kategorie_neu)
            _protokoll(db, "Kategorie umbenannt", kategorie_neu, alt={"name": z["kategorie"]},
                       neu={"name": kategorie_neu}, grund=f"Fahrzeug {alt} umbenannt")
        if kontostaende(laden(db)) != vorher:                  # Probe
            raise Fehler("Bei dieser Änderung würden sich Kontostände ändern – es wurde nichts geändert.")
        _protokoll(db, "Fahrzeug geändert", name, alt=alt_werte, neu=neu_werte)
    return aenderungen


def fahrzeug_loeschbar(db, name: str) -> bool:
    return not any(db.execute(f"SELECT 1 FROM {t} WHERE fahrzeug = ?", (name,)).fetchone()
                   for t in FAHRZEUG_TABELLEN)


def letzte_autoabrechnung(db, fahrzeug: str) -> dict | None:
    zeile = db.execute("SELECT * FROM auto_abrechnungen WHERE fahrzeug = ? ORDER BY bis DESC LIMIT 1",
                       (fahrzeug,)).fetchone()
    return dict(zeile) if zeile else None


def _pruefe_auto_offen(db, fahrzeug: str, monat: str):
    letzte = letzte_autoabrechnung(db, fahrzeug)
    if letzte and monat <= letzte["bis"]:
        raise Fehler(f"{fahrzeug}: Der Zeitraum bis {letzte['bis']} ist bereits abgerechnet.")


def auto_stapel_eintragen(db, fahrzeug: str, eintraege: list) -> list[int]:
    """Trägt Fahrten, Tankungen, Fixkosten oder sonstige Kosten eines Fahrzeugs ein – GANZ ODER GAR NICHT.
    Fehler werden pro Zeile gesammelt (StapelFehler), wie bei den Ausgaben."""
    fz, fahrten, *_ = auto_daten(db, fahrzeug)
    personen, kategorien = laden(db).personen, _alle_kategorien(db)
    fahrzeug_kategorien = fahrzeug_kategorien_liste(db)
    nicht_im_fahrtenbuch = {z["name"] for z in db.execute("SELECT name FROM kategorien WHERE fahrtenbuch = 0")}
    fehler: dict[int, str] = {}
    for i, e in enumerate(eintraege):
        try:
            if isinstance(e, Fahrt):
                _pruefe_auto_offen(db, fahrzeug, monat_von(e.datum))
                auto.pruefe_mitfahrer([e], personen, kategorien)
                for name in e.mitfahrer:
                    if name in fahrzeug_kategorien:
                        raise Fehler(f"'{name}' ist die Kategorie eines Fahrzeugs und kann kein Mitfahrer sein.")
                    if name in nicht_im_fahrtenbuch:
                        raise Fehler(f"„{name}“ ist im Fahrtenbuch nicht auswählbar (Anteile → Kategorien).")
                _pruefe_konto_offen(db, *e.mitfahrer)
                # REGEL: Fahrten werden in der Reihenfolge des Papier-Fahrtenbuchs
                # eingetragen. Ein km-Stand, der nicht über dem letzten liegt, wird NICHT still als
                # frühere Fahrt einsortiert, sondern abgelehnt – meist ist es ein Tippfehler.
                letzter = max((f.km_ende for f in fahrten), default=fz.km_start)
                # REGEL: Lücken im Fahrtenbuch werden abgelehnt – sonst würden
                # die fehlenden km still der nächsten Fahrt (oder niemandem) zugerechnet.
                if e.km_anfang is not None and e.km_anfang != letzter:
                    if e.km_anfang > letzter:
                        raise Fehler(f"Zwischen {letzter} und {e.km_anfang} fehlen {e.km_anfang - letzter} km im "
                                     f"Fahrtenbuch – bitte die fehlende Fahrt davor eintragen.")
                    raise Fehler(f"km-Stand am Anfang ({e.km_anfang}) liegt vor dem Ende der vorigen Fahrt "
                                 f"({letzter}) – Fahrten überschneiden sich. Bitte im Fahrtenbuch nachsehen.")
                if e.km_ende <= letzter:
                    wo = "der letzten eingetragenen Fahrt" if fahrten else "dem km-Stand vor der ersten Fahrt"
                    raise Fehler(f"km-Stand {e.km_ende} ist nicht größer als bei {wo} ({letzter}). "
                                 f"Bitte im Fahrtenbuch nachsehen – Fahrten in der Reihenfolge des Fahrtenbuchs eintragen.")
                auto.km_je_fahrt(fz, fahrten + [e])        # km-Stände und Datum passen zur ganzen Reihe
                fahrten.append(e)                          # die nächste Zeile wird gegen diese mitgeprüft
            elif isinstance(e, (Tankung, SonstigeKosten, Fixkosten)):
                if e.betrag <= 0:
                    raise Fehler("Der Betrag muss größer als 0 sein.")
                _pruefe_konto_offen(db, e.bezahlt_von)
                if e.bezahlt_von not in {p.name for p in personen}:
                    raise Fehler(f"Unbekannte Person '{e.bezahlt_von}'.")
                if isinstance(e, Fixkosten):
                    auto.anzahl_monate(e.gueltig_von, e.gueltig_bis)     # Zeitraum nicht leer
                    _pruefe_auto_offen(db, fahrzeug, e.gueltig_von)      # nicht in Abgerechnetes zurück
                else:
                    _pruefe_auto_offen(db, fahrzeug, monat_von(e.datum))
            else:
                raise Fehler(f"Unbekannte Eintragsart: {e!r}")
        except Fehler as f:
            fehler[i] = str(f)
    if fehler:
        raise StapelFehler(fehler)
    with schreiben(db):
        return [_auto_speichern(db, fahrzeug, e) for e in eintraege]


def _auto_speichern(db, fahrzeug: str, e) -> int:
    if isinstance(e, Fahrt):
        tabelle = "fahrten"
        nr = db.execute("INSERT INTO fahrten (fahrzeug, datum, km_ende, mitfahrer) VALUES (?, ?, ?, ?)",
                        (fahrzeug, e.datum.isoformat(), e.km_ende, json.dumps(e.mitfahrer, ensure_ascii=False))).lastrowid
    elif isinstance(e, Tankung):
        tabelle = "tankungen"
        nr = db.execute("INSERT INTO tankungen (fahrzeug, datum, betrag, bezahlt_von, kommentar) VALUES (?, ?, ?, ?, ?)",
                        (fahrzeug, e.datum.isoformat(), str(e.betrag), e.bezahlt_von, e.kommentar)).lastrowid
    elif isinstance(e, Fixkosten):
        tabelle = "fixkosten"
        nr = db.execute("INSERT INTO fixkosten (fahrzeug, bezeichnung, betrag, bezahlt_von, gueltig_von, gueltig_bis) "
                        "VALUES (?, ?, ?, ?, ?, ?)",
                        (fahrzeug, e.bezeichnung, str(e.betrag), e.bezahlt_von, e.gueltig_von, e.gueltig_bis)).lastrowid
    else:
        tabelle = "sonstige_fahrzeugkosten"
        nr = db.execute("INSERT INTO sonstige_fahrzeugkosten (fahrzeug, datum, betrag, bezahlt_von, bezeichnung, teile) "
                        "VALUES (?, ?, ?, ?, ?, ?)",
                        (fahrzeug, e.datum.isoformat(), str(e.betrag), e.bezahlt_von, e.bezeichnung, "[]")).lastrowid
    _protokoll(db, "eingetragen", f"{tabelle} #{nr}", neu=_zeile(db, tabelle, nr))
    return nr


def fahrt_eintragen(db, fahrzeug: str, f: Fahrt) -> int:
    """Kurzform für einen Eintrag (für Tests und Skripte; die Oberfläche nimmt auto_stapel_eintragen)."""
    return auto_stapel_eintragen(db, fahrzeug, [f])[0]


def tankung_eintragen(db, fahrzeug: str, t: Tankung) -> int:
    """Kurzform für einen Eintrag (für Tests und Skripte; die Oberfläche nimmt auto_stapel_eintragen)."""
    return auto_stapel_eintragen(db, fahrzeug, [t])[0]


def fixkosten_eintragen(db, fahrzeug: str, fk: Fixkosten) -> int:
    """Kurzform für einen Eintrag (für Tests und Skripte; die Oberfläche nimmt auto_stapel_eintragen)."""
    return auto_stapel_eintragen(db, fahrzeug, [fk])[0]


def sonstige_kosten_eintragen(db, fahrzeug: str, s: SonstigeKosten) -> int:
    """Kurzform für einen Eintrag (für Tests und Skripte; die Oberfläche nimmt auto_stapel_eintragen)."""
    return auto_stapel_eintragen(db, fahrzeug, [s])[0]


def auto_eintraege(db, fahrzeug: str, tabelle: str) -> list[dict]:
    """Gespeicherte Einträge einer Fahrzeug-Tabelle (für die Listen in der Oberfläche)."""
    if tabelle not in AUTO_TABELLEN:
        raise Fehler(f"'{tabelle}' ist keine Fahrzeug-Tabelle.")
    reihenfolge = "km_ende" if tabelle == "fahrten" else ("gueltig_von, id" if tabelle == "fixkosten" else "datum, id")
    return [dict(z) for z in db.execute(f"SELECT * FROM {tabelle} WHERE fahrzeug = ? ORDER BY {reihenfolge}", (fahrzeug,))]


AUTO_TABELLEN = ("fahrten", "tankungen", "fixkosten", "sonstige_fahrzeugkosten")


def auto_eintrag_loeschen(db, tabelle: str, nr: int, grund: str):
    if tabelle not in AUTO_TABELLEN:
        raise Fehler(f"'{tabelle}' ist keine Fahrzeug-Tabelle.")
    alt = _zeile(db, tabelle, nr)
    if alt is None:
        raise Fehler(f"Eintrag {tabelle} #{nr} gibt es nicht.")
    _pruefe_auto_offen(db, alt["fahrzeug"], alt["gueltig_von"] if tabelle == "fixkosten" else alt["datum"][:7])
    with schreiben(db):
        db.execute(f"DELETE FROM {tabelle} WHERE id = ?", (nr,))
        _protokoll(db, "gelöscht", f"{tabelle} #{nr}", alt=alt, grund=grund)


def fahrzeug_kategorien_liste(db) -> set[str]:
    """Kategorien, die als 'Etikett' eines Fahrzeugs dienen (z. B. 'Auto (Micra)') – keine Mitfahrer."""
    return {z["kategorie"] for z in db.execute("SELECT kategorie FROM fahrzeuge")}


def _alle_kategorien(db) -> list[str]:
    return [z["name"] for z in db.execute("SELECT name FROM kategorien WHERE name != ? ORDER BY rowid",
                                          (OHNE_KATEGORIE,))]


def auto_daten(db, fahrzeug: str):
    """Lädt alles zu einem Fahrzeug: (Fahrzeug, Fahrten, Tankungen, Fixkosten, sonstige Kosten)."""
    z = db.execute("SELECT * FROM fahrzeuge WHERE name = ?", (fahrzeug,)).fetchone()
    if z is None:
        raise Fehler(f"Unbekanntes Fahrzeug '{fahrzeug}'.")
    fz = Fahrzeug(z["name"], z["kategorie"], z["km_start"], z["halter"],
                  None if z["verschleiss_pro_km"] is None else Fraction(z["verschleiss_pro_km"]))
    fahrten = [Fahrt(date.fromisoformat(r["datum"]), r["km_ende"], json.loads(r["mitfahrer"]))
               for r in db.execute("SELECT * FROM fahrten WHERE fahrzeug = ? ORDER BY km_ende", (fahrzeug,))]
    tankungen = [Tankung(date.fromisoformat(r["datum"]), Fraction(r["betrag"]), r["bezahlt_von"], r["kommentar"])
                 for r in db.execute("SELECT * FROM tankungen WHERE fahrzeug = ? ORDER BY id", (fahrzeug,))]
    fixkosten = [Fixkosten(r["bezeichnung"], Fraction(r["betrag"]), r["bezahlt_von"], r["gueltig_von"], r["gueltig_bis"])
                 for r in db.execute("SELECT * FROM fixkosten WHERE fahrzeug = ? ORDER BY id", (fahrzeug,))]
    sonstige = [SonstigeKosten(date.fromisoformat(r["datum"]), Fraction(r["betrag"]), r["bezahlt_von"],
                               r["bezeichnung"])
                for r in db.execute("SELECT * FROM sonstige_fahrzeugkosten WHERE fahrzeug = ? ORDER BY id", (fahrzeug,))]
    return fz, fahrten, tankungen, fixkosten, sonstige


def auto_vorschau(db, fahrzeug: str, von: str, bis: str) -> auto.Autoabrechnung:
    """Rechnet die Abrechnung aus, OHNE etwas zu speichern."""
    fz, fahrten, tankungen, fixkosten, sonstige = auto_daten(db, fahrzeug)
    return auto.abrechnen(fz, fahrten, tankungen, fixkosten, sonstige,
                          laden(db).personen, _alle_kategorien(db), von, bis)


def auto_abrechnen(db, fahrzeug: str, von: str, bis: str) -> auto.Autoabrechnung:
    """Rechnet den Zeitraum eines Fahrzeugs ab und bucht die Ausgaben im Monat 'bis'."""
    return auto_abrechnen_mehrere(db, [fahrzeug], von, bis)[fahrzeug]


def auto_zeitraum_pruefen(db, fahrzeug: str, von: str, bis: str):
    """Zeiträume eines Fahrzeugs müssen lückenlos aufeinander folgen; der Buchungsmonat muss offen sein."""
    letzte = letzte_autoabrechnung(db, fahrzeug)
    if letzte and von != naechster_monat(letzte["bis"]):
        raise Fehler(f"{fahrzeug}: Die nächste Abrechnung muss am {naechster_monat(letzte['bis'])} beginnen.")
    auto.anzahl_monate(von, bis)                            # Zeitraum nicht leer
    try:
        pruefe_offen(db, bis)
    except Fehler as f:
        raise Fehler(f"{fahrzeug}: {f} Gebucht wird im Monat „bis“ – der muss offen sein. "
                     f"Bitte „bis“ auf {offener_monat(db)} oder später setzen.") from None


def auto_abrechnen_mehrere(db, fahrzeuge: list[str], von: str, bis: str) -> dict[str, auto.Autoabrechnung]:
    """Rechnet mehrere Fahrzeuge für denselben Zeitraum ab – GANZ ODER GAR NICHT.
    Gibt es bei einem Fahrzeug ein Problem, wird keines gebucht, und die Meldung nennt alle Probleme."""
    ergebnisse, fehler = {}, []
    for name in fahrzeuge:
        try:
            auto_zeitraum_pruefen(db, name, von, bis)
            ergebnisse[name] = auto_vorschau(db, name, von, bis)
        except Fehler as f:
            fehler.append(str(f) if str(f).startswith(name) else f"{name}: {f}")
    if fehler:
        raise Fehler(" · ".join(fehler))
    nachher = laden(db)
    for e in ergebnisse.values():
        nachher.ausgaben += e.ausgaben
    alle_posten(nachher)                                    # alles zusammen probeweise durchrechnen
    _pruefe_geschlossene_konten(laden(db), nachher)
    with schreiben(db):
        for name, e in ergebnisse.items():
            nummern = [_ausgabe_speichern(db, a) for a in e.ausgaben]
            db.execute("INSERT INTO auto_abrechnungen (fahrzeug, von, bis, ausgaben, erstellt_am) VALUES (?, ?, ?, ?, ?)",
                       (name, von, bis, json.dumps(nummern), datetime.now().isoformat(timespec="seconds")))
            _protokoll(db, "Autoabrechnung", f"{name} {von} bis {bis}",
                       neu={"ausgaben": nummern, "kostenpool": anzeigen(e.kostenpool), "gesamt_km": str(e.gesamt_km)})
    return ergebnisse


def auto_abrechnung_aufheben(db, fahrzeug: str, grund: str):
    """Macht die letzte Autoabrechnung rückgängig (z. B. weil eine Fahrt fehlte).
    Geht nur, solange ihr Buchungsmonat noch offen ist."""
    if not grund.strip():
        raise Fehler("Bitte einen Grund angeben.")
    letzte = letzte_autoabrechnung(db, fahrzeug)
    if letzte is None:
        raise Fehler(f"{fahrzeug} hat noch keine Abrechnung.")
    pruefe_offen(db, letzte["bis"])
    with schreiben(db):
        for nr in json.loads(letzte["ausgaben"]):
            alt = _zeile(db, "ausgaben", nr)
            db.execute("DELETE FROM ausgaben WHERE id = ?", (nr,))
            _protokoll(db, "gelöscht", f"ausgaben #{nr}", alt=alt, grund=grund)
        db.execute("DELETE FROM auto_abrechnungen WHERE id = ?", (letzte["id"],))
        _protokoll(db, "Autoabrechnung aufgehoben", f"{fahrzeug} {letzte['von']} bis {letzte['bis']}", grund=grund)
