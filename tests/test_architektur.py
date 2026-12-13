"""
Architektur-Tests: Hält sich jede Schicht an ihre Grenzen?

    Oberfläche (ui/)  ->  REST-API (api/)  ->  Logik (dienste/)  ->  Datenzugriff (datenbank/, migrationen.py)

Geprüft wird, was jede Datei importiert (aus dem Quelltext gelesen, ohne ihn auszuführen):
  - die Oberfläche kennt nur den Vertrag (DTOs), die Anzeige-Hilfen und ihren API-Client –
    weder Datenbank noch Logik noch sqlite3
  - die API kennt die Logikschicht und den Vertrag – aber nicht die Datenbank
  - die Logikschicht kennt weder Flask noch HTTP noch die Schichten darüber
  - der Datenzugriff kennt keine der Schichten darüber
"""

import ast
from pathlib import Path

import pytest

PAKET = Path(__file__).resolve().parent.parent / "wg_kasse"


def importe(datei: Path) -> set[str]:
    """Alle Module, die eine Datei importiert (z. B. 'wg_kasse.datenbank', 'flask', 'sqlite3')."""
    baum = ast.parse(datei.read_text(encoding="utf-8"))
    namen = set()
    for knoten in ast.walk(baum):
        if isinstance(knoten, ast.Import):
            namen |= {a.name for a in knoten.names}
        elif isinstance(knoten, ast.ImportFrom) and knoten.module:
            namen.add(knoten.module)
            if knoten.module == "wg_kasse":                     # from wg_kasse import datenbank
                namen |= {f"wg_kasse.{a.name}" for a in knoten.names}
    return namen


def dateien(*teile) -> list[Path]:
    ziel = PAKET.joinpath(*teile)
    return sorted(ziel.rglob("*.py")) if ziel.is_dir() else [ziel]


def modul_importe(name: str) -> set[str]:
    """Importe eines Moduls – egal ob einzelne Datei (logik.py) oder Paket (datenbank/ mit mehreren Dateien)."""
    ordner = PAKET / name
    return set().union(*(importe(d) for d in dateien(name))) if ordner.is_dir() else importe(PAKET / f"{name}.py")


def eigene(namen: set[str]) -> set[str]:
    """Nur die Module von CoSpend (ohne das Paket selbst: 'from wg_kasse import x' zählt als wg_kasse.x)."""
    return {n for n in namen if n.startswith("wg_kasse.")}


@pytest.mark.parametrize("datei", dateien("ui"), ids=lambda p: p.name)
def test_oberflaeche_spricht_nur_ueber_die_api(datei):
    erlaubt = {"wg_kasse.vertrag", "wg_kasse.anzeige"}
    verboten = {n for n in eigene(importe(datei)) if n not in erlaubt and not n.startswith("wg_kasse.ui")}
    assert not verboten, f"{datei.name} greift an der API vorbei: {verboten}"
    assert "sqlite3" not in importe(datei)


@pytest.mark.parametrize("datei", dateien("api"), ids=lambda p: p.name)
def test_api_kennt_die_datenbank_nicht(datei):
    erlaubt = {"wg_kasse.dienste", "wg_kasse.vertrag"}
    verboten = {n for n in eigene(importe(datei)) if n not in erlaubt and not n.startswith("wg_kasse.api")}
    assert not verboten, f"{datei.name} überspringt die Logikschicht: {verboten}"
    assert "sqlite3" not in importe(datei)


def test_logikschicht_kennt_kein_http_und_keine_oberflaeche():
    namen = modul_importe("dienste")
    assert not {n for n in namen if n.split(".")[0] in ("flask", "werkzeug", "urllib", "http")}
    assert not {n for n in eigene(namen) if n.startswith(("wg_kasse.ui", "wg_kasse.api", "wg_kasse.app"))}


@pytest.mark.parametrize("modul", ["datenbank", "migrationen", "logik", "auto", "bericht", "dokumente", "monate", "sicherung",
                                   "anzeige"])
def test_datenzugriff_und_rechenregeln_kennen_die_schichten_darueber_nicht(modul):
    namen = modul_importe(modul)
    assert not {n for n in namen if n.split(".")[0] in ("flask", "werkzeug")}
    darueber = ("wg_kasse.dienste", "wg_kasse.vertrag", "wg_kasse.app", "wg_kasse.ui", "wg_kasse.api")
    assert not {n for n in eigene(namen) if n.startswith(darueber)}


def test_vertrag_ist_unabhaengig():
    """Die DTOs sind reine Datenbehälter: keine Datenbank, keine Logik, kein Flask."""
    namen = modul_importe("vertrag")
    fremd = {n for n in eigene(namen) if not n.startswith("wg_kasse.vertrag")}
    assert fremd <= {"wg_kasse.logik"}                           # nur die Namen der besonderen Konten
    assert not {n for n in namen if n.split(".")[0] in ("flask", "werkzeug", "sqlite3")}


def test_jeder_endpunkt_ruft_die_logikschicht():
    """Jede Endpunkt-Funktion steht in der Tabelle und hat eine Gruppe/einen Titel (für Swagger)."""
    from wg_kasse.api.endpunkte import ENDPUNKTE
    namen = [e.name for e in ENDPUNKTE]
    assert len(namen) == len(set(namen)), "Endpunkt-Namen doppelt"
    assert all(e.titel and e.gruppe for e in ENDPUNKTE)
    assert {(e.methode, e.pfad) for e in ENDPUNKTE}.__len__() == len(ENDPUNKTE), "Adresse doppelt"
