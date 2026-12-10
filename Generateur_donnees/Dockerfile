FROM python:3.11-alpine

WORKDIR /app
COPY requirements.txt .
RUN pip install --no-cache-dir -r requirements.txt

RUN addgroup -S appgroup && adduser -S -G appgroup appuser \
 && mkdir /data && chown appuser:appgroup /data
COPY generer_donnees.py rejeu_capteur.py generer.sh ./
RUN chmod +x generer.sh

ENV PYTHONUNBUFFERED=1 \
    FICHIER=/data/donnees.csv
USER appuser

# Les données couvrent les 24 h précédant leur génération : elles sont produites au
# démarrage (service "generateur"), pas à la construction de l'image.
# Par défaut, le conteneur rejoue le capteur indiqué par CAPTEUR.
CMD ["python", "rejeu_capteur.py"]
