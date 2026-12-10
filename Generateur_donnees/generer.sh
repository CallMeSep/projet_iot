#!/bin/sh
# Génère le fichier de mesures des 24 dernières heures (script officiel, cas énergie).
# Le fichier existant est conservé : un capteur qui redémarre relit le MÊME fichier.
# REGENERER=1 le remplace (utilisé par scripts/reinitialiser.sh).
set -e
FICHIER=/data/donnees.csv

if [ -f "$FICHIER" ] && [ "${REGENERER:-0}" != "1" ]; then
    echo "$FICHIER existant conservé"
    exit 0
fi

python generer_donnees.py --cas energie --graine "${GRAINE:?GRAINE manquante}" --sortie "$FICHIER" --solution
