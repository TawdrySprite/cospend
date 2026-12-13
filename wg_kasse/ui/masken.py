"""
masken.py – Wie die Eingabetabellen aussehen: welche Spalten, Überschriften und Feldarten.
Das ist reine Oberfläche. Was aus einer Zeile gespeichert wird, entscheidet die Logikschicht
(dienste.eintrag_bauen / auto_eintrag_bauen) – sie bekommt die Zeilen als {Feldname: Text}.
"""

import re

# Spalten der Eingabetabellen: (Feldname, Überschrift, Feldart)
# Seit v2.1 vier Masken (Daniel, 02.12.2026: Ausgaben sind nur Ausgaben, Spenden getrennt).
# Reihenfolge = Reihenfolge im Menü „Eintragen“ und in der Checkliste.
ARTEN = {
    # Eine Person hat etwas für die WG ausgelegt -> Ausgabe, verteilt nach dem Schlüssel der Kategorie
    "ausgaben": {"titel": "Ausgaben", "spalten": [
        ("wer", "Wer hat bezahlt", "person"), ("kategorie", "Kategorie", "kategorie"),
        ("betrag", "Betrag", "betrag"), ("kommentar", "Kommentar", "text")]},
    # Geld auf dem Konto (ohne Spenden), ohne Auswahl einer Art:
    #   Von wem = eine Person -> Zahlung an ihr Konto
    #   sonst (GmbH, Verein …) -> Einnahme, gutgeschrieben nach dem Schlüssel der Kategorie
    "geldeingaenge": {"titel": "Geldeingänge", "spalten": [
        ("datum", "Tag", "datum"), ("von", "Von wem", "geber"), ("betrag", "Betrag", "betrag"),
        ("kategorie", "Kategorie (nur Einnahmen)", "kategorie"), ("notiz", "Notiz", "text")]},
    # Spende eingegangen -> Spendentopf
    "spendeneinnahmen": {"titel": "Spendeneinnahmen", "spalten": [
        ("datum", "Tag", "datum"), ("betrag", "Betrag", "betrag"),
        ("spender", "Spender (optional)", "text"), ("zweck", "Zweck (optional)", "text")]},
    # Aus den Spenden bezahlt (Tag immer Pflicht):
    #   Person                  -> Ausgabe „100 % Spendentopf“: die Person bekommt es erstattet
    #   „Spendenkonto (direkt)“ -> Spende mit Minus: niemand bekommt etwas, nur der Spendentopf sinkt
    "spendenausgaben": {"titel": "Spendenausgaben", "spalten": [
        ("datum", "Tag", "datum"), ("wer", "Wer hat bezahlt", "zahler"),
        ("kategorie", "Kategorie (optional)", "kategorie_optional"),
        ("betrag", "Betrag", "betrag"), ("kommentar", "Wofür / an wen", "text")]},
}
# Alte Adressen führen zur passenden Maske.
ALTE_ARTEN = {"zahlungen": "geldeingaenge", "einnahmen": "geldeingaenge", "spenden": "spendeneinnahmen"}

FUER_WEN_SPALTEN = 5          # so viele "Für wen"-Spalten zeigt das Fahrtenbuch mindestens (mehr per Knopf)


def fahrten_spalten(anzahl: int = FUER_WEN_SPALTEN) -> list[tuple]:
    """Spalten des Fahrtenbuchs: km Anfang (wird vorgeschlagen), km Ende, dann m1, m2, … "Für wen"."""
    return ([("km_anfang", "km-Stand Anfang", "km_anfang"), ("km_ende", "km-Stand Ende", "zahl")] +
            [(f"m{i}", f"Für wen {i}", "mitfahrer") for i in range(1, max(anzahl, FUER_WEN_SPALTEN) + 1)])


def fuer_wen_felder(z) -> list[str]:
    """Die Felder m1, m2, … m12 in der richtigen Reihenfolge (beliebig viele)."""
    return sorted((k for k in z if re.fullmatch(r"m\d+", k)), key=lambda k: int(k[1:]))


AUTO_ARTEN = {
    "fahrten": {"titel": "Fahrtenbuch", "spalten": fahrten_spalten()},
    "tankungen": {"titel": "Tanken", "spalten": [
        ("bezahlt_von", "Bezahlt von", "person"),
        ("betrag", "Betrag", "betrag"), ("kommentar", "Kommentar", "text")]},
    "fixkosten": {"titel": "Fixkosten (im Voraus bezahlt)", "spalten": [
        ("bezeichnung", "Bezeichnung (z. B. Versicherung)", "text"), ("betrag", "Betrag", "betrag"),
        ("bezahlt_von", "Bezahlt von", "person"), ("gueltig_von", "gültig von", "monat"),
        ("gueltig_bis", "gültig bis", "monat")]},
    "sonstige": {"titel": "Sonstige Kosten", "spalten": [
        ("bezeichnung", "Bezeichnung (z. B. Reifen)", "text"),
        ("bezahlt_von", "Bezahlt von", "person"), ("betrag", "Betrag", "betrag")]},
}


def tabellen_zeilen(form, spalten) -> list[dict]:
    """Liest die Eingabetabelle aus dem Formular: eine Liste von {Feldname: Text}."""
    werte = {feld: form.getlist(feld) for feld, _, _ in spalten}
    anzahl = max((len(v) for v in werte.values()), default=0)
    return [{feld: (werte[feld][i] if i < len(werte[feld]) else "") for feld in werte} for i in range(anzahl)]
