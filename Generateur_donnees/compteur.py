#!/usr/bin/env python3
"""Générateur PROVISOIRE de données pour le cas A (énergie).

ATTENTION : ce script n'est PAS le generer_donnees.py fourni par l'enseignant.
Le format (colonnes, identifiants, anomalies) est une hypothèse. Il sert à
monter la plateforme en attendant le script officiel, à utiliser pour le rendu.

Exemples :
  python3 compteur.py --graine 42                    # un fichier par compteur
  python3 compteur.py --graine 42 --par batiment     # un fichier par bâtiment
  python3 compteur.py --graine 42 --jours 1 --dossier donnees
"""
import argparse
import csv
import math
import os
import random
from datetime import datetime, timedelta, timezone

import config

COMPTEURS = [  # (identifiant, bâtiment, puissance de base en watts)
    ("compteur-01", "batiment-A", 1800),
    ("compteur-02", "batiment-A", 2500),
    ("compteur-03", "batiment-B", 1200),
    ("compteur-04", "batiment-B", 5000),
]
PAS = timedelta(seconds=config.PAS_SECONDES)
COLONNE = {"compteur": 1, "batiment": 2}  # position de la colonne dans une ligne


def puissance_normale(base, instant, rng):
    """Consommation plus forte en journée, avec un peu de bruit."""
    heure = instant.hour + instant.minute / 60
    cycle = 0.5 + 0.5 * math.sin((heure - 8) / 24 * 2 * math.pi)
    return round(base * (0.6 + 0.8 * cycle) + rng.gauss(0, base * 0.05), 1)

def debut_des_donnees(option, jours):
    """Date fixe par défaut ; 'maintenant' pour que les données se terminent à l'heure actuelle."""
    if option == "maintenant":
        fin = datetime.now(timezone.utc).replace(second=0, microsecond=0)
        fin -= timedelta(minutes=fin.minute % 5)        # aligné sur un pas de 5 minutes
        return fin - timedelta(days=jours)
    return datetime.fromisoformat(option)


def generer(graine, jours,debut_option):
    """Retourne la liste des mesures et la description des anomalies injectées."""
    rng = random.Random(graine)
    debut = debut_des_donnees(debut_option, jours)
    nb_points = int(timedelta(days=jours) / PAS)

    # Une anomalie de chaque type, placée selon la graine.
    c_depassement, c_muet, c_impossible = rng.sample(range(len(COMPTEURS)), 3)
    i_depassement = rng.randrange(nb_points // 4, nb_points // 2)
    i_muet = rng.randrange(nb_points // 2, nb_points - 30)
    i_impossible = rng.randrange(10, nb_points - 10)

    anomalies = [
        ("dépassement (1 h)", COMPTEURS[c_depassement][0], debut + i_depassement * PAS),
        ("compteur muet (2 h)", COMPTEURS[c_muet][0], debut + i_muet * PAS),
        ("valeur impossible", COMPTEURS[c_impossible][0], debut + i_impossible * PAS),
    ]

    lignes = []
    for i in range(nb_points):
        instant = debut + i * PAS
        for c, (ident, batiment, base) in enumerate(COMPTEURS):
            valeur = puissance_normale(base, instant, rng)
            if c == c_depassement and i_depassement <= i < i_depassement + 12:
                valeur = round(valeur * 3, 1)          # dépassement pendant 1 h
            if c == c_muet and i_muet <= i < i_muet + 24:
                continue                               # compteur muet pendant 2 h
            if c == c_impossible and i == i_impossible:
                valeur = -500.0                        # valeur impossible
            lignes.append((instant.isoformat(), ident, batiment, valeur))
    return lignes, anomalies


def ecrire(lignes, dossier, par):
    """Écrit un fichier par compteur (ou par bâtiment) et retourne les chemins."""
    os.makedirs(dossier, exist_ok=True)
    col = COLONNE[par]
    chemins = []
    for nom in sorted({ligne[col] for ligne in lignes}):
        chemin = config.chemin_fichier(nom, dossier)
        selection = [ligne for ligne in lignes if ligne[col] == nom]
        with open(chemin, "w", newline="") as f:
            w = csv.writer(f)
            w.writerow(config.ENTETE)
            w.writerows(selection)
        print(f"{len(selection):5d} mesures -> {chemin}")
        chemins.append(chemin)
    return chemins

def main():
    p = argparse.ArgumentParser(description="Générateur provisoire de données (cas A)")
    p.add_argument("--graine", type=int, required=True, help="graine de l'équipe")
    p.add_argument("--jours", type=int, required=True)
    p.add_argument("--debut", default="2026-11-02T00:00:00+00:00",
                   help="date de début ISO avec fuseau (défaut : date fixe), ou 'maintenant'")
    p.add_argument("--dossier", default=config.DOSSIER_DONNEE,
                   help="dossier où écrire les fichiers (défaut : variable DOSSIER_DONNEE)")
    p.add_argument("--par", choices=["compteur", "batiment"], default="compteur",
                   help="un fichier par compteur (défaut) ou par bâtiment")
    args = p.parse_args()

    print(f"Génération : graine={args.graine} jours={args.jours} debut={args.debut} "
          f"dossier={os.path.abspath(args.dossier)}")
    lignes, anomalies = generer(args.graine, args.jours, args.debut)
    ecrire(lignes, args.dossier, args.par)
    print("Anomalies injectées :")
    for type_, compteur, instant in anomalies:
        print(f"  - {type_:20s} {compteur}  à partir de {instant.isoformat()}")

if __name__ == "__main__":
    main()