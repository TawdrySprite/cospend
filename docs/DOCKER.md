# CoSpend mit Docker

> Stand 02.12.2026: `Dockerfile` und `docker-compose.yml` sind geschrieben. Der getrennte Betrieb von API und
> Oberfläche über HTTP ist ohne Docker getestet (`tests/test_getrennt.py`). **Im Container selbst ist es noch
> nicht ausprobiert**, weil Docker auf dem Entwicklungsrechner noch nicht installiert ist (dafür braucht es
> Adminrechte).

## Einmal vorbereiten

1. Docker Desktop installieren. Dafür braucht man **Administratorrechte**, unter Windows auch WSL2.
2. Neben `docker-compose.yml` eine Datei **`.env`** anlegen. Sie gehört **nicht** in git, `.gitignore` schließt
   sie aus:
   ```
   COSPEND_PASSWORT=hier-ein-langes-passwort
   COSPEND_API_PASSWORT=ein-anderes-langes-passwort
   ```
   Benutzernamen sind `kasse` (Browser) und `api`. Ändern kann man sie mit `COSPEND_BENUTZER` und
   `COSPEND_API_BENUTZER`.

## Starten und beenden

```
docker compose up -d --build     # bauen und im Hintergrund starten
docker compose logs -f           # zusehen (Strg+C beendet nur das Zusehen)
docker compose down              # beenden – die Daten bleiben im Volume
```

- Seiten: <http://127.0.0.1:5000> (Login `kasse` + `COSPEND_PASSWORT`)
- Swagger: <http://127.0.0.1:8000/api/docs> (Login `api` + `COSPEND_API_PASSWORT`)

## Daten

Die Datenbank liegt im Volume **`cospend-daten`** unter `/daten/wg_kasse.db`, die Sicherungen unter
`/daten/sicherungen/`. Nur `docker compose down -v` löscht das Volume, also **Vorsicht** mit `-v`.

**Bestehende Daten übernehmen**, z. B. aus `CoSpend-Programm-v1.1.0\daten`:
```
docker compose up -d                       # einmal starten, damit das Volume existiert
docker compose stop api
docker compose cp wg_kasse.db api:/daten/wg_kasse.db
docker compose run --rm --user root api chown 1000:1000 /daten/wg_kasse.db   # Datei dem Programm geben
docker compose start api                   # beim Start: Sicherung + Migrationen
```
**Sichern** (Kopie aus dem Container holen):
```
docker compose cp api:/daten/wg_kasse.db ./wg_kasse_sicherung.db
```

## Aufbau

Ein Bild (`Dockerfile`) wird für zwei Container benutzt:

| Container | Befehl | Port | Aufgabe |
|---|---|---|---|
| `api` | `python -m wg_kasse.start api` | 8000 | REST-API, hält die Datenbank (Volume) |
| `oberflaeche` | `python -m wg_kasse.start oberflaeche` | 5000 | Seiten im Browser, spricht per HTTP mit `http://api:8000` |

Beide Ports sind nur auf dem eigenen Rechner erreichbar (`127.0.0.1`). Die Container laufen nicht als root.

## Auf einem Server

Basic Auth schickt das Passwort unverschlüsselt (nur Base64). Auf einem Server muss deshalb **HTTPS** davor,
z. B. mit [Caddy](https://caddyserver.com) als Reverse-Proxy, der auf `127.0.0.1:5000` weiterleitet. Port 8000
sollte man dort nicht nach außen öffnen.
