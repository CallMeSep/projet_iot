#!/usr/bin/env bash
# Repart de zéro : nouveau fichier de données (24 dernières heures), mesures et alertes
# effacées, détection réinitialisée, rejeu relancé avec un départ commun.
# Usage : scripts/reinitialiser.sh [VITESSE]   (défaut 600 ; 60 = 24 h en 24 min, pour la démo)
set -euo pipefail
cd "$(dirname "$0")/.."

VITESSE="${1:-600}"
CAPTEURS="cpt-b1-01 cpt-b1-02 cpt-b2-01"

set -a; . ./.env; set +a

echo "Arrêt des capteurs"
docker compose stop $CAPTEURS

echo "Suppression des mesures, alertes et rejets"
docker compose exec -T influxdb influx delete \
  --org "$INFLUXDB_ORG" --bucket "$INFLUXDB_BUCKET" --token "$INFLUXDB_TOKEN" \
  --start 1970-01-01T00:00:00Z --stop 2100-01-01T00:00:00Z

echo "Nouveau fichier de données (graine $GRAINE)"
REGENERER=1 docker compose run --rm generateur

echo "Réinitialisation de la détection (Node-RED)"
docker compose restart nodered

echo "Relance du rejeu (VITESSE=$VITESSE, départ commun dans 10 s)"
DEPART=$(( $(date +%s) + 10 )) VITESSE="$VITESSE" docker compose up -d --no-deps $CAPTEURS
echo "Terminé. Suivi : docker compose logs -f cpt-b1-01"
