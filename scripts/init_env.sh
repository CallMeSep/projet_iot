#!/usr/bin/env bash
# Crée le fichier .env à partir de .env.example en générant chaque secret vide.
# Aucun secret ne circule : chaque machine (binôme, enseignant, CI) génère les siens.
#
# Usage : scripts/init_env.sh          (refuse d'écraser un .env existant)
#         scripts/init_env.sh --force  (recrée .env : supprimer aussi les volumes InfluxDB/Grafana)
set -euo pipefail
cd "$(dirname "$0")/.."

if [[ -f .env && "${1:-}" != "--force" ]]; then
  echo ".env existe déjà : rien n'est modifié (--force pour le recréer)." >&2
  exit 1
fi
[[ -f .env.example ]] || { echo ".env.example introuvable" >&2; exit 1; }

secret() { openssl rand -hex "$1"; }

umask 077                                   # .env lisible par vous seul
: > .env
while IFS= read -r ligne || [[ -n "$ligne" ]]; do
  ligne="${ligne%$'\r'}"
  if [[ "$ligne" =~ ^([A-Z_]+)=[[:space:]]*$ ]]; then
    cle="${BASH_REMATCH[1]}"
    case "$cle" in
      *TOKEN*)               echo "$cle=$(secret 32)" >> .env ;;
      *PASSWORD*|*SECRET*)   echo "$cle=$(secret 16)" >> .env ;;
      *) echo "Valeur manquante dans .env.example : $cle (à remplir à la main)" >&2
         echo "$ligne" >> .env ;;
    esac
  else
    echo "$ligne" >> .env
  fi
done < .env.example

echo ".env créé ($(grep -c '=' .env) variables). Il est ignoré par Git : ne le commitez pas."
if docker volume ls -q 2>/dev/null | grep -q 'influxdb_data'; then
  echo "Attention : un volume InfluxDB existe déjà avec les anciens secrets." >&2
  echo "  docker compose down && docker volume rm \$(basename \"\$PWD\")_influxdb_data \$(basename \"\$PWD\")_grafana_data" >&2
fi
