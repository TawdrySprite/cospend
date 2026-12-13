"""
anzeige.py – Beträge und Zahlen zum Ansehen formatieren (Seiten, Excel, PDF, Bilder).

Hier wird nichts gerechnet und nichts gespeichert: CoSpend rechnet immer mit exakten Brüchen (Fraction);
gerundet wird nur hier, ganz am Ende, für die Anzeige.
"""

from decimal import ROUND_HALF_UP, Decimal
from fractions import Fraction

# Erklärung unter der Tabelle „Details je Person“ – gleich auf der Seite, im Excel und im PDF.
# (Umbuchungen gibt es nur noch als Rundungsausgleich bei der Endabrechnung.)
HINWEIS_DETAILS = ("Kategorien: Minus = eigener Kostenanteil, Plus = Gutschrift aus Einnahmen. "
                   "Sonstiges = Stornos, Umbuchungen.")


def anzeigen(betrag: Fraction) -> str:
    """Rundet NUR für die Anzeige auf 2 Nachkommastellen: 100/3 -> '33,33 €'."""
    dezimal = Decimal(betrag.numerator) / Decimal(betrag.denominator)
    gerundet = dezimal.quantize(Decimal("0.01"), rounding=ROUND_HALF_UP)
    text = f"{gerundet:,.2f}"                                  # 1,234.56
    text = text.replace(",", "X").replace(".", ",").replace("X", ".")  # 1.234,56
    return f"{text} €"


def euro_pm(b: Fraction) -> str:
    """Veränderung mit Vorzeichen: '+12,00 €' / '-12,00 €'."""
    return ("+" if b > 0 else "") + anzeigen(b)


def zahl_kurz(f: Fraction) -> str:
    """Fraction(1234, 100) -> '12,34', Fraction(50) -> '50' (exakt, ohne Rundung)."""
    d = Decimal(f.numerator) / Decimal(f.denominator)
    return format(d.normalize(), "f").replace(".", ",")


def prozent_text(p: Fraction) -> str:
    """Fraction(100, 9) -> '11,1 %' (nur für die Anzeige gerundet)."""
    return f"{Decimal(p.numerator) / Decimal(p.denominator):.1f} %".replace(".", ",")


def anteil_text(a: Fraction) -> str:
    """Fraction(290, 3) -> '96,7' (Ø Anteil, nur für die Anzeige gerundet)."""
    return prozent_text(a).removesuffix(" %").removesuffix(",0")
