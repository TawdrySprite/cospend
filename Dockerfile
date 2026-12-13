# CoSpend als Container. EIN Bild für beide Teile – was startet, sagt der Befehl:
#   python -m wg_kasse.start api           REST-API (Port 8000), Daten im Volume /daten
#   python -m wg_kasse.start oberflaeche   Oberfläche (Port 5000), spricht per HTTP mit der API
# Zusammen gestartet werden beide mit docker-compose.yml.
FROM python:3.14-slim

ENV PYTHONDONTWRITEBYTECODE=1 \
    PYTHONUNBUFFERED=1 \
    COSPEND_HOST=0.0.0.0 \
    COSPEND_DB=/daten/wg_kasse.db

WORKDIR /app
COPY requirements.txt .
RUN pip install --no-cache-dir -r requirements.txt

COPY wg_kasse ./wg_kasse

# nicht als root laufen; /daten gehört dem Programm-Benutzer
RUN useradd --create-home --uid 1000 cospend && mkdir -p /daten && chown cospend:cospend /daten
USER cospend

VOLUME ["/daten"]
EXPOSE 8000 5000
CMD ["python", "-m", "wg_kasse.start", "api"]
