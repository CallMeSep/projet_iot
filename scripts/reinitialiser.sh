#!/usr/bin/env bash
# Remet la chaîne à zéro : efface mesures et alertes, réinitialise la détection, relance le rejeu.
# Usage : scripts/reinitialiser.sh [PAUSE]   (défaut 5 ; 0.2 pour un rejeu rapide de vérification)
set -euo pipefail
cd "$(dirname "$0")/.."

PAUSE="${1:-5}"
COMPTEURS="compteur-01 compteur-02 compteur-03 compteur-04"

set -a; . ./.env; set +a

echo "Arrêt des compteurs"
docker compose stop $COMPTEURS

echo "Suppression des mesures et alertes"
docker compose exec -T influxdb influx delete \
  --org "$INFLUXDB_ORG" --bucket "$INFLUXDB_BUCKET" --token "$INFLUXDB_TOKEN" \
  --start 1970-01-01T00:00:00Z --stop 2100-01-01T00:00:00Z

echo "Réinitialisation de l'état de détection (Node-RED)"
docker compose restart nodered


echo "Relance du rejeu (PAUSE=$PAUSE s, départ commun dans 10 s)"
DEPART=$(( $(date +%s) + 10 )) PAUSE="$PAUSE" docker compose up -d $COMPTEURS
echo "Terminé. Suivi : docker compose logs -f compteur-01"