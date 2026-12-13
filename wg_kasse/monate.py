"""
monate.py – Rechnen mit Monaten.

Ein Monat ist in CoSpend immer ein Text im Format JJJJ-MM (z. B. '2027-03'). Dadurch lassen sich Monate
einfach vergleichen und sortieren: '2027-03' < '2027-11' < '2028-01'.
"""

from datetime import date

MONATSNAMEN = ["Januar", "Februar", "März", "April", "Mai", "Juni", "Juli", "August", "September",
               "Oktober", "November", "Dezember"]


def monat_von(datum: date) -> str:
    """date(2027, 3, 15) -> '2027-03'."""
    return f"{datum.year}-{datum.month:02d}"


def naechster_monat(monat: str) -> str:
    """'2027-12' -> '2028-01'."""
    jahr, mon = int(monat[:4]), int(monat[5:])
    return f"{jahr + 1}-01" if mon == 12 else f"{jahr}-{mon + 1:02d}"


def vormonat(monat: str) -> str:
    """'2028-01' -> '2027-12'."""
    jahr, mon = int(monat[:4]), int(monat[5:])
    return f"{jahr - 1}-12" if mon == 1 else f"{jahr}-{mon - 1:02d}"


def monate_von_bis(von: str, bis: str) -> list[str]:
    """'2027-11', '2028-02' -> ['2027-11', '2027-12', '2028-01', '2028-02'] (leer, wenn bis vor von liegt)."""
    ergebnis, m = [], von
    while m <= bis:
        ergebnis.append(m)
        m = naechster_monat(m)
    return ergebnis


def monat_lang(monat: str) -> str:
    """'2027-01' -> 'Januar 2027'."""
    return f"{MONATSNAMEN[int(monat[5:]) - 1]} {monat[:4]}"
