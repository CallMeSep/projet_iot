#!/usr/bin/env python3
"""Propose un seuil de dépassement par capteur, à partir de l'observation des données.

Méthode (à reprendre dans le rapport) :
  1. on écarte les valeurs physiquement impossibles (< 0 W ou > PUISSANCE_MAX_W) ;
  2. on prend le 95e centile (P95) de chaque capteur : la consommation haute « normale »,
     insensible aux quelques mesures d'un pic (moins de 5 % des mesures) ;
  3. seuil = 1,15 x P95, arrondi à la centaine supérieure : 15 % de marge au-dessus
     du haut de la journée normale ;
  4. on vérifie sur les données : mesures au-dessus du seuil = uniquement le pic.

Usage : python3 scripts/seuils.py donnees.csv
        (dans la plateforme : docker compose run --rm --no-deps cpt-b1-01 cat /data/donnees.csv > donnees.csv)
"""
import csv
import math
import sys
from collections import defaultdict

PUISSANCE_MAX_W = 30000   # même borne que la validation Node-RED
MARGE = 1.15


def centile(valeurs, q):
    v = sorted(valeurs)
    return v[int(q * (len(v) - 1))]


def main(chemin):
    par_capteur = defaultdict(list)
    with open(chemin, newline="", encoding="utf-8") as f:
        for ligne in csv.DictReader(f):
            par_capteur[ligne["capteur"]].append((ligne["horodatage"], float(ligne["puissance_w"])))

    print(f"{'capteur':10} {'mesures':>7} {'médiane':>8} {'P95':>7} {'max normal':>10} {'seuil':>6}  au-dessus du seuil")
    seuils = {}
    for capteur in sorted(par_capteur):
        mesures = par_capteur[capteur]
        valides = [v for _, v in mesures if 0 <= v <= PUISSANCE_MAX_W]
        p95 = centile(valides, 0.95)
        seuil = math.ceil(MARGE * p95 / 100) * 100
        seuils[capteur] = seuil
        dessus = [(t, v) for t, v in mesures if seuil < v <= PUISSANCE_MAX_W]
        normal_max = max(v for v in valides if v <= seuil)
        detail = ", ".join(f"{t[11:16]} {v:.0f} W" for t, v in dessus) or "aucune"
        print(f"{capteur:10} {len(mesures):7d} {centile(valides, 0.5):8.0f} {p95:7.0f} {normal_max:10.0f} {seuil:6d}  {detail}")

    impossibles = [(c, t, v) for c, m in par_capteur.items() for t, v in m if not 0 <= v <= PUISSANCE_MAX_W]
    for c, t, v in impossibles:
        print(f"valeur impossible (rejetée par la validation) : {c} {t} {v} W")

    print("\nÀ coller dans le nœud de détection :")
    print("const SEUILS = {")
    for capteur, seuil in seuils.items():
        print(f'    "{capteur}": {seuil},')
    print("};")


if __name__ == "__main__":
    main(sys.argv[1] if len(sys.argv) > 1 else "donnees.csv")
