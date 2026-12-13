"""
filter.py – Jinja-Filter für die Vorlagen: wie Beträge, Zahlen und Daten in den Seiten erscheinen.
"""

from datetime import date
from fractions import Fraction

from flask import Flask
from markupsafe import Markup

from wg_kasse.anzeige import anteil_text, anzeigen, prozent_text, zahl_kurz


def filter_einrichten(app: Flask):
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
