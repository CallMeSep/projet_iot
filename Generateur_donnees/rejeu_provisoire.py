#!/usr/bin/env python3
"""Rejeu PROVISOIRE : publie les mesures d'un compteur sur un broker MQTT, en accéléré.

ATTENTION : ce script n'est PAS le rejeu.py fourni par l'enseignant.

Configuration par variables d'environnement (un argument en ligne de commande l'emporte) :
  COMPTEUR        identité du conteneur ; sert à trouver le fichier et à nommer le client MQTT
  DOSSIER_DONNEE  dossier des données (voir config.py)
  FICHIER         chemin complet du fichier, pour un cas particulier
  MQTT_HOST       adresse du broker (défaut : localhost)
  MQTT_USER, MQTT_PASSWORD   identifiants MQTT (obligatoires si le broker refuse l'anonyme)
  PAUSE           secondes réelles entre deux pas de 5 minutes des données
  DEPART          instant de départ commun (secondes Unix) pour synchroniser les compteurs

Robustesse :
  - "connecté" n'est annoncé qu'après l'acceptation réelle du broker (CONNACK) ;
  - broker injoignable au démarrage : nouvel essai avec attente croissante (1 s -> 30 s) ;
  - connexion perdue en cours de rejeu : reconnexion automatique, la mesure est renvoyée ;
  - arrêt propre sur Ctrl+C et sur "docker stop" (SIGTERM).

Exemple sans broker :
  COMPTEUR=compteur-01 python3 rejeu_provisoire.py --simulation --pause 0
"""
import argparse
import csv
import json
import logging
import os
import signal
import sys
import threading
import time
from datetime import datetime

import config

QOS = 1
DELAI_MAX = 30            # secondes, attente maximale entre deux essais de connexion
ATTENTE_CONNACK = 30      # secondes pour obtenir l'accord du broker
ATTENTE_PUBLICATION = 10  # secondes pour obtenir l'accusé de réception (PUBACK)

journal = logging.getLogger("rejeu")


# --- Configuration ---------------------------------------------------------

def lire_arguments():
    compteur = os.environ.get("COMPTEUR")
    defaut = config.chemin_fichier(compteur) if compteur else None
    depart = os.environ.get("DEPART")

    p = argparse.ArgumentParser(description="Rejeu provisoire de mesures vers MQTT")
    p.add_argument("--fichier", default=os.environ.get("FICHIER", defaut))
    p.add_argument("--hote", default=os.environ.get("MQTT_HOST", "localhost"))
    p.add_argument("--port", type=int, default=1883)
    p.add_argument("--pause", type=float, default=float(os.environ.get("PAUSE", "1.0")),
                   help="secondes réelles entre deux pas de temps des données")
    p.add_argument("--depart", type=float, default=float(depart) if depart else None,
                   help="instant de départ commun, en secondes Unix (date +%%s)")
    p.add_argument("--simulation", action="store_true",
                   help="affiche les messages sans se connecter au broker")
    args = p.parse_args()
    if not args.fichier:
        p.error("indiquer --fichier, ou la variable FICHIER ou COMPTEUR")
    args.compteur = compteur
    return args


# --- MQTT ------------------------------------------------------------------

def connecter(args):
    """Retourne un client connecté ET accepté par le broker, qui se reconnecte seul."""
    import paho.mqtt.client as mqtt  # import local : inutile en mode --simulation

    client = mqtt.Client(mqtt.CallbackAPIVersion.VERSION2, client_id=args.compteur or "")
    utilisateur = os.environ.get("MQTT_USER")
    if utilisateur:
        client.username_pw_set(utilisateur, os.environ.get("MQTT_PASSWORD"))
    client.reconnect_delay_set(min_delay=1, max_delay=DELAI_MAX)

    accepte = threading.Event()

    def on_connect(client, userdata, flags, reason_code, properties):
        if reason_code.is_failure:
            journal.error("connexion refusée par le broker : %s", reason_code)
        else:
            journal.info("connecté au broker %s:%s", args.hote, args.port)
            accepte.set()

    def on_disconnect(client, userdata, flags, reason_code, properties):
        accepte.clear()
        if reason_code.is_failure:
            journal.warning("connexion perdue (%s), reconnexion automatique", reason_code)
        else:
            journal.info("déconnecté du broker")

    client.on_connect = on_connect
    client.on_disconnect = on_disconnect

    delai = 1
    while True:
        try:
            client.connect(args.hote, args.port, keepalive=60)
            break
        except OSError as e:
            journal.warning("broker injoignable (%s), nouvel essai dans %s s", e, delai)
            time.sleep(delai)
            delai = min(delai * 2, DELAI_MAX)

    client.loop_start()
    if not accepte.wait(timeout=ATTENTE_CONNACK):
        client.loop_stop()
        raise SystemExit(f"pas de connexion après {ATTENTE_CONNACK} s : "
                         "vérifier MQTT_HOST, MQTT_USER et MQTT_PASSWORD")
    return client


def publier(client, sujet, message):
    """Publie en QoS 1 et recommence tant que le broker n'a pas accusé réception.

    Si la connexion est perdue, on attend la reconnexion automatique puis on renvoie
    la même mesure. Un éventuel doublon est sans effet : l'écriture dans InfluxDB est
    idempotente (même mesure, mêmes tags, même horodatage).
    """
    signale = False
    while True:
        if client.is_connected():
            info = client.publish(sujet, message, qos=QOS)
            try:
                info.wait_for_publish(timeout=ATTENTE_PUBLICATION)
                if info.is_published():
                    if signale:
                        journal.info("publication reprise")
                    return
            except RuntimeError:  # connexion perdue pendant la publication
                pass
        if not signale:
            journal.warning("broker indisponible, la mesure sera renvoyée après reconnexion")
            signale = True
        time.sleep(1)


def fermer(client):
    if client is not None:
        client.loop_stop()
        client.disconnect()


# --- Rejeu -----------------------------------------------------------------

def lire_mesures(chemin):
    with open(chemin, newline="") as f:
        yield from csv.DictReader(f)


def preparer_message(ligne):
    """Retourne (sujet, charge utile JSON) pour une ligne du fichier."""
    sujet = config.SUJET.format(**ligne)
    message = json.dumps({
        "horodatage": ligne["horodatage"],   # heure de la mesure, pas de l'envoi
        "compteur": ligne["compteur"],
        "batiment": ligne["batiment"],
        "puissance_w": float(ligne["puissance_w"]),
    })
    return sujet, message


def attendre_son_tour(depart, origine, instant, pause):
    """Dort jusqu'à l'heure d'envoi de la mesure.

    L'heure est calculée depuis le départ commun, pas depuis l'envoi précédent :
    des compteurs lancés avec le même DEPART et la même PAUSE restent alignés, sans dérive.
    """
    pas = (instant - origine).total_seconds() / config.PAS_SECONDES
    attente = depart + pas * pause - time.time()
    if attente > 0:
        time.sleep(attente)


def rejouer(args, client):
    """Publie chaque mesure à son heure et retourne le nombre de messages envoyés."""
    nb = 0
    depart = args.depart or time.time()
    origine = None  # horodatage de la première mesure du fichier

    for ligne in lire_mesures(args.fichier):
        instant = datetime.fromisoformat(ligne["horodatage"])
        origine = origine or instant
        attendre_son_tour(depart, origine, instant, args.pause)

        sujet, message = preparer_message(ligne)
        if client is None:
            print(sujet, message)
        else:
            publier(client, sujet, message)

        nb += 1
        if nb == 1 or nb % 50 == 0:
            journal.info("%d messages envoyés (temps des données : %s)", nb, ligne["horodatage"])
    return nb


# --- Point d'entrée --------------------------------------------------------

def arret_demande(signum, frame):
    # "docker stop" envoie SIGTERM : on le transforme en KeyboardInterrupt
    # pour passer par le même arrêt propre que Ctrl+C.
    raise KeyboardInterrupt


def main():
    args = lire_arguments()
    logging.basicConfig(
        stream=sys.stderr, level=logging.INFO,
        format=f"%(asctime)s [{args.compteur or 'rejeu'}] %(message)s", datefmt="%H:%M:%S")
    signal.signal(signal.SIGTERM, arret_demande)

    journal.info("démarrage : fichier=%s pause=%ss depart=%s", args.fichier, args.pause,
                 args.depart or "immédiat")
    if not os.path.exists(args.fichier):
        journal.error("fichier introuvable : %s (vérifier COMPTEUR et DOSSIER_DONNEE)", args.fichier)
        sys.exit(1)

    client = None
    nb = 0
    try:
        client = None if args.simulation else connecter(args)
        nb = rejouer(args, client)
    except KeyboardInterrupt:
        journal.info("rejeu interrompu")
    finally:
        fermer(client)
    journal.info("terminé : %d messages envoyés", nb)


if __name__ == "__main__":
    main()