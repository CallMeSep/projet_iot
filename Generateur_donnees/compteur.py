#!/usr/bin/env python3
"""Générateur PROVISOIRE de données pour le cas A (énergie).

ATTENTION : ce script n'est PAS le generer_donnees.py fourni par l'enseignant.
Le format (colonnes, identifiants, anomalies) est une hypothèse. Il sert à
monter la plateforme en attendant le script officiel, à utiliser pour le rendu.

Organisation :
  Compteur     un compteur : identité, bâtiment, puissance de base, profil de consommation
  Anomalie     une anomalie injectée : type, compteur, début, durée
  Generateur   produit les mesures de tous les compteurs et place les anomalies (graine)
  ExportCSV    écrit un fichier par compteur ou par bâtiment

Reproductible : une même graine donne exactement les mêmes données et les mêmes anomalies.

Exemples :
  python3 compteur.py --graine 42 --jours 29                    # un fichier par compteur
  python3 compteur.py --graine 42 --jours 29 --par batiment     # un fichier par bâtiment
  python3 compteur.py --graine 42 --jours 1 --dossier donnees
  python3 compteur.py --graine 42 --jours 2 --debut maintenant  # données finissant maintenant
"""
import argparse
import csv
import math
import os
import random
from dataclasses import dataclass
from datetime import datetime, timedelta, timezone

import config

PAS = timedelta(seconds=config.PAS_SECONDES)


# --- Modèle ----------------------------------------------------------------

@dataclass(frozen=True)
class Compteur:
    ident: str
    batiment: str
    base: float  # puissance de base, en watts

    def puissance_normale(self, instant, rng):
        """Consommation plus forte en journée (60 % à 140 % de la base), avec 5 % de bruit."""
        heure = instant.hour + instant.minute / 60
        cycle = 0.5 + 0.5 * math.sin((heure - 8) / 24 * 2 * math.pi)
        return round(self.base * (0.6 + 0.8 * cycle) + rng.gauss(0, self.base * 0.05), 1)


COMPTEURS = [
    Compteur("compteur-01", "batiment-A", 1800),
    Compteur("compteur-02", "batiment-A", 2500),
    Compteur("compteur-03", "batiment-B", 1200),
    Compteur("compteur-04", "batiment-B", 5000),
]


@dataclass(frozen=True)
class Anomalie:
    libelle: str
    compteur: str
    indice: int        # pas de temps où l'anomalie commence
    duree: int         # nombre de pas concernés
    debut: datetime

    def active(self, compteur, indice):
        """Vrai si cette anomalie touche ce compteur à ce pas de temps."""
        return compteur == self.compteur and self.indice <= indice < self.indice + self.duree


# --- Génération ------------------------------------------------------------

class Generateur:
    """Produit les mesures de tous les compteurs, avec une anomalie de chaque type.

    L'ordre des tirages aléatoires est fixe : ne pas le modifier, sinon une même
    graine ne donnerait plus les mêmes données.
    """

    DUREE_DEPASSEMENT = 12   # pas de 5 min = 1 h
    FACTEUR_DEPASSEMENT = 3
    DUREE_MUET = 24          # pas de 5 min = 2 h
    VALEUR_IMPOSSIBLE = -500.0

    def __init__(self, graine, jours, debut="2026-11-02T00:00:00+00:00", compteurs=COMPTEURS):
        if jours < 1:
            raise ValueError("--jours doit valoir au moins 1")
        self.graine = graine
        self.jours = jours
        self.compteurs = compteurs
        self.debut = self.debut_des_donnees(debut, jours)
        self.nb_points = int(timedelta(days=jours) / PAS)

    @staticmethod
    def debut_des_donnees(option, jours):
        """Date ISO (fuseau UTC si absent), ou 'maintenant' pour finir à l'heure actuelle."""
        if option == "maintenant":
            fin = datetime.now(timezone.utc).replace(second=0, microsecond=0)
            fin -= timedelta(minutes=fin.minute % 5)        # aligné sur un pas de 5 minutes
            return fin - timedelta(days=jours)
        debut = datetime.fromisoformat(option)
        if debut.tzinfo is None:                            # date sans fuseau : UTC
            debut = debut.replace(tzinfo=timezone.utc)
        return debut

    def generer(self):
        """Retourne (lignes, anomalies). Une ligne = (horodatage ISO, compteur, bâtiment, W)."""
        rng = random.Random(self.graine)
        depassement, muet, impossible = self._placer_anomalies(rng)

        lignes = []
        for i in range(self.nb_points):
            instant = self.debut + i * PAS
            for c in self.compteurs:
                valeur = c.puissance_normale(instant, rng)   # tirée même si le compteur est muet
                if depassement.active(c.ident, i):
                    valeur = round(valeur * self.FACTEUR_DEPASSEMENT, 1)
                if muet.active(c.ident, i):
                    continue
                if impossible.active(c.ident, i):
                    valeur = self.VALEUR_IMPOSSIBLE
                lignes.append((instant.isoformat(), c.ident, c.batiment, valeur))
        return lignes, [depassement, muet, impossible]

    def _placer_anomalies(self, rng):
        """Choisit 3 compteurs différents et le moment de chaque anomalie."""
        n = self.nb_points
        c_dep, c_muet, c_imp = rng.sample(range(len(self.compteurs)), 3)
        i_dep = rng.randrange(n // 4, n // 2)
        i_muet = rng.randrange(n // 2, n - 30)
        i_imp = rng.randrange(10, n - 10)

        def anomalie(libelle, c, i, duree):
            return Anomalie(libelle, self.compteurs[c].ident, i, duree, self.debut + i * PAS)

        return (
            anomalie("dépassement (1 h)", c_dep, i_dep, self.DUREE_DEPASSEMENT),
            anomalie("compteur muet (2 h)", c_muet, i_muet, self.DUREE_MUET),
            anomalie("valeur impossible", c_imp, i_imp, 1),
        )


# --- Export ----------------------------------------------------------------

class ExportCSV:
    """Écrit un fichier CSV par compteur (défaut) ou par bâtiment."""

    COLONNE = {"compteur": 1, "batiment": 2}  # position de la colonne dans une ligne

    def __init__(self, dossier, par="compteur"):
        self.dossier = dossier
        self.colonne = self.COLONNE[par]

    def ecrire(self, lignes):
        """Écrit les fichiers et retourne leurs chemins."""
        os.makedirs(self.dossier, exist_ok=True)
        chemins = []
        for nom in sorted({ligne[self.colonne] for ligne in lignes}):
            chemin = config.chemin_fichier(nom, self.dossier)
            selection = [ligne for ligne in lignes if ligne[self.colonne] == nom]
            with open(chemin, "w", newline="") as f:
                w = csv.writer(f)
                w.writerow(config.ENTETE)
                w.writerows(selection)
            print(f"{len(selection):5d} mesures -> {chemin}")
            chemins.append(chemin)
        return chemins


# --- Point d'entrée --------------------------------------------------------

def main():
    p = argparse.ArgumentParser(description="Générateur provisoire de données (cas A)")
    p.add_argument("--graine", type=int, required=True, help="graine de l'équipe")
    p.add_argument("--jours", type=int, required=True, help="nombre de jours (au moins 1)")
    p.add_argument("--debut", default="2026-11-02T00:00:00+00:00",
                   help="date de début ISO (UTC si aucun fuseau), ou 'maintenant'")
    p.add_argument("--dossier", default=config.DOSSIER_DONNEE,
                   help="dossier où écrire les fichiers (défaut : variable DOSSIER_DONNEE)")
    p.add_argument("--par", choices=["compteur", "batiment"], default="compteur",
                   help="un fichier par compteur (défaut) ou par bâtiment")
    args = p.parse_args()

    try:
        generateur = Generateur(args.graine, args.jours, args.debut)
    except ValueError as e:
        p.error(str(e))

    print(f"Génération : graine={args.graine} jours={args.jours} "
          f"debut={generateur.debut.isoformat()} dossier={os.path.abspath(args.dossier)}")
    lignes, anomalies = generateur.generer()
    ExportCSV(args.dossier, args.par).ecrire(lignes)

    print("Anomalies injectées :")
    for a in anomalies:
        print(f"  - {a.libelle:20s} {a.compteur}  à partir de {a.debut.isoformat()}")


if __name__ == "__main__":
    main()
