"""
client.py – So spricht die Oberfläche mit der REST-API. Die Oberfläche kennt NUR diesen Weg.

Zwei Transportwege, gleiche Anfragen:
  - InProzess: API und Oberfläche laufen im selben Programm (start.bat, Tests). Die Anfrage wird
    direkt an die API-Anwendung übergeben (WSGI) – wie über HTTP, nur ohne Netzwerk.
  - Http:      API läuft woanders (Docker: eigener Container). Echte HTTP-Anfragen.
Beide schicken die Anmeldung (Basic Auth) der Oberfläche an die API mit.

Antworten werden mit vertrag.aus_json in DTOs verwandelt. Meldet die API einen Fehler (4xx),
gibt es ApiFehler mit dem FehlerDTO darin (Text, Zeilen, Felder).
"""

import json
import urllib.error
import urllib.parse
import urllib.request
from email.message import Message

from wg_kasse.anmeldung import Zugang
from wg_kasse.vertrag import ErledigtDTO, FehlerDTO, aus_json, nach_json

PRAEFIX = "/api/v1"


class ApiFehler(Exception):
    """Die API hat abgelehnt. .status = HTTP-Status, .dto = FehlerDTO (fehler, zeilen, felder, meldungen)."""
    def __init__(self, status: int, dto: FehlerDTO):
        self.status, self.dto = status, dto
        super().__init__(dto.fehler)

    @property
    def zeilen(self) -> dict[int, str]:
        return self.dto.zeilen


def pfad(*teile) -> str:
    """Adressteile sicher zusammensetzen: pfad('personen', 'Jo Anne', 'auszug') -> 'personen/Jo%20Anne/auszug'."""
    return "/".join(urllib.parse.quote(str(t), safe="") for t in teile)


class ApiClient:
    def __init__(self, transport):
        self.transport = transport

    # --- Daten ----------------------------------------------------------------------
    def get(self, adresse: str, typ, **abfrage):
        return aus_json(typ, self._json("GET", adresse, abfrage))

    def post(self, adresse: str, koerper=None, typ=None, **abfrage):
        return self._schicken("POST", adresse, koerper, typ, abfrage)

    def put(self, adresse: str, koerper=None, typ=None, **abfrage):
        return self._schicken("PUT", adresse, koerper, typ, abfrage)

    def patch(self, adresse: str, koerper=None, typ=None, **abfrage):
        return self._schicken("PATCH", adresse, koerper, typ, abfrage)

    def delete(self, adresse: str, typ=None, **abfrage):
        return self._schicken("DELETE", adresse, None, typ, abfrage)

    def datei(self, adresse: str, **abfrage) -> tuple[bytes, str, str]:
        """Für Excel/PDF/PNG: (Inhalt, Dateiname, Medientyp)."""
        status, kopf, inhalt = self._roh("GET", adresse, abfrage, None)
        nachricht = Message()
        nachricht["content-disposition"] = kopf.get("Content-Disposition", "")
        name = nachricht.get_filename() or "datei"
        return inhalt, name, kopf.get("Content-Type", "application/octet-stream").split(";")[0]

    # --- intern ---------------------------------------------------------------------
    def _schicken(self, methode, adresse, koerper, typ, abfrage):
        daten = self._json(methode, adresse, abfrage, nach_json(koerper) if koerper is not None else None)
        return aus_json(typ or ErledigtDTO, daten)

    def _json(self, methode, adresse, abfrage, koerper=None):
        status, kopf, inhalt = self._roh(methode, adresse, abfrage, koerper)
        return json.loads(inhalt.decode("utf-8"))

    def _roh(self, methode, adresse, abfrage, koerper):
        abfrage = {k: v for k, v in abfrage.items() if v is not None}
        ziel = f"{PRAEFIX}/{adresse.lstrip('/')}" + (("?" + urllib.parse.urlencode(abfrage)) if abfrage else "")
        status, kopf, inhalt = self.transport(methode, ziel,
                                              json.dumps(koerper, ensure_ascii=False).encode() if koerper is not None else None)
        if status >= 400:
            try:
                dto = aus_json(FehlerDTO, json.loads(inhalt.decode("utf-8")))
            except (ValueError, KeyError):
                dto = FehlerDTO(f"Die API antwortet mit {status}.")
            raise ApiFehler(status, dto)
        return status, kopf, inhalt


def in_prozess(api_app, zugang: Zugang | None):
    """Transport: die API-Anwendung direkt aufrufen (gleicher Prozess)."""
    from werkzeug.test import Client
    client = Client(api_app)
    kopf_anmeldung = {"Authorization": zugang.kopfzeile()} if zugang else {}

    def senden(methode, ziel, koerper):
        antwort = client.open(ziel, method=methode, data=koerper,
                              headers={**kopf_anmeldung, **({"Content-Type": "application/json"} if koerper else {})})
        return antwort.status_code, antwort.headers, antwort.get_data()
    return senden


def http(basis_url: str, zugang: Zugang | None, zeitlimit: float = 60):
    """Transport: echte HTTP-Anfragen an basis_url (z. B. http://api:8000 im Docker-Netz)."""
    basis = basis_url.rstrip("/")

    def senden(methode, ziel, koerper):
        anfrage = urllib.request.Request(basis + ziel, data=koerper, method=methode)
        if zugang:
            anfrage.add_header("Authorization", zugang.kopfzeile())
        if koerper is not None:
            anfrage.add_header("Content-Type", "application/json")
        try:
            with urllib.request.urlopen(anfrage, timeout=zeitlimit) as antwort:
                return antwort.status, dict(antwort.headers), antwort.read()
        except urllib.error.HTTPError as f:
            return f.code, dict(f.headers), f.read()
    return senden
