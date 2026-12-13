"""
anmeldung.py – Der einfache Login (HTTP Basic Auth) für Oberfläche und API.

Basic Auth heißt: Der Browser (oder ein anderes Programm) schickt bei jeder Anfrage Benutzername und
Passwort mit. Fehlen sie oder sind sie falsch, antwortet der Server mit 401 und der Browser zeigt sein
Anmeldefenster. Zwei Zugänge:
  - Oberfläche: für die Menschen im Browser
  - API:        für die Oberfläche selbst (und für Swagger/andere Programme)

WICHTIG: Basic Auth schickt das Passwort nur leicht verschlüsselt (Base64 = umkehrbar). Auf dem eigenen
Rechner (127.0.0.1) ist das in Ordnung. Läuft CoSpend auf einem Server, MUSS davor HTTPS stehen
(z. B. ein Reverse-Proxy wie Caddy oder nginx) – sonst kann jemand im Netz das Passwort mitlesen.

Woher die Zugänge kommen:
  - Start mit start.bat:  Datei daten/zugang.ini (beim ersten Start mit Zufallspasswörtern angelegt)
  - Docker:               Umgebungsvariablen COSPEND_BENUTZER, COSPEND_PASSWORT,
                          COSPEND_API_BENUTZER, COSPEND_API_PASSWORT (siehe docker-compose.yml)
"""

import base64
import configparser
import hmac
import os
import secrets
from dataclasses import dataclass
from pathlib import Path


@dataclass(frozen=True)
class Zugang:
    benutzer: str
    passwort: str

    def kopfzeile(self) -> str:
        """Der Wert für den HTTP-Kopf 'Authorization', den ein Programm mitschicken muss."""
        return "Basic " + base64.b64encode(f"{self.benutzer}:{self.passwort}".encode()).decode()

    def passt(self, autorisierung) -> bool:
        """autorisierung: request.authorization von Flask (oder None). Vergleich in konstanter Zeit,
        damit man das Passwort nicht über die Antwortzeit erraten kann."""
        if autorisierung is None or autorisierung.type != "basic":
            return False
        benutzer_ok = hmac.compare_digest((autorisierung.username or "").encode(), self.benutzer.encode())
        passwort_ok = hmac.compare_digest((autorisierung.password or "").encode(), self.passwort.encode())
        return benutzer_ok and passwort_ok


def aus_umgebung(praefix: str) -> Zugang | None:
    """COSPEND_BENUTZER/COSPEND_PASSWORT (praefix 'COSPEND') bzw. COSPEND_API_… – None, wenn nicht gesetzt."""
    benutzer, passwort = os.environ.get(f"{praefix}_BENUTZER"), os.environ.get(f"{praefix}_PASSWORT")
    if not benutzer or not passwort:
        return None
    return Zugang(benutzer, passwort)


def aus_datei(pfad: Path) -> tuple[Zugang, Zugang, bool]:
    """Liest daten/zugang.ini (Oberfläche, API). Gibt es die Datei nicht, wird sie mit zufälligen
    Passwörtern angelegt. Rückgabe: (Oberfläche, API, neu angelegt?)."""
    ini = configparser.ConfigParser()
    neu = not pfad.exists()
    if neu:
        ini["oberflaeche"] = {"benutzer": "kasse", "passwort": secrets.token_urlsafe(9)}
        ini["api"] = {"benutzer": "api", "passwort": secrets.token_urlsafe(18)}
        pfad.parent.mkdir(parents=True, exist_ok=True)
        with open(pfad, "w", encoding="utf-8") as f:
            f.write("# Zugangsdaten für CoSpend (Basic Login). Passwort ändern: hier ändern, Programm neu starten.\n"
                    "# [oberflaeche] = Anmeldung im Browser, [api] = Anmeldung der Oberfläche an der API / Swagger.\n")
            ini.write(f)
    else:
        ini.read(pfad, encoding="utf-8")
    return (Zugang(ini["oberflaeche"]["benutzer"], ini["oberflaeche"]["passwort"]),
            Zugang(ini["api"]["benutzer"], ini["api"]["passwort"]), neu)
