"""
anzeige.py – Zahlen hübsch anzeigen (für die Oberfläche). Hier wird nichts gerechnet und nichts gespeichert:
nur exakte Beträge zum Ansehen gerundet. Die Funktionen stehen in logik.py und bericht.py, weil auch
Excel/PDF sie brauchen; die Oberfläche bekommt sie über diese eine Datei.
"""

from wg_kasse.bericht import anteil_text, prozent_text, zahl_kurz  # noqa: F401
from wg_kasse.logik import anzeigen  # noqa: F401
