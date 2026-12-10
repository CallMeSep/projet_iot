#!/usr/bin/env python3
"""Rejeu d'un capteur : publie sur MQTT les mesures d'UN capteur du fichier officiel.

Adapté du rejeu.py fourni par l'enseignant : même sujet, même contenu JSON, même
facteur de vitesse. Différences : un conteneur par capteur, connexion robuste
(attente du CONNACK, reconnexion, renvoi), départ commun pour synchroniser les capteurs.

  Sujet   : campus/<batiment en minuscules>/energie/<capteur>
  Contenu : {"horodatage": "...Z", "capteur": "cpt-b1-01", "batiment": "B1", "puissance_w": 4200.5}

Configuration (variables d'environnement, un argument en ligne de commande l'emporte) :
  CAPTEUR         capteur à rejouer (cpt-b1-01…) ; vide = tous les capteurs du fichier
  FICHIER         fichier produit par generer_donnees.py (défaut : /data/donnees.csv)
  MQTT_HOST, MQTT_PORT, MQTT_USER, MQTT_PASSWORD
  VITESSE         facteur d'accélération : 600 = 10 min de données par seconde, 1 = temps réel, 0 = sans attente
  DEPART          instant de départ commun (secondes Unix), identique pour tous les capteurs

Exemple sans broker :
  CAPTEUR=cpt-b1-01 python3 rejeu_capteur.py --fichier donnees.csv --vitesse 0 --simulation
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

journal = logging.getLogger("rejeu")

CHAMPS_TEXTE = ("horodatage", "capteur", "batiment", "luminaire", "zone")
CHAMPS_ENTIERS = ("etat",)


# --- Format officiel (repris de rejeu.py) ----------------------------------

def sujet(ligne):
    if "capteur" in ligne:
        return f"campus/{ligne['batiment'].lower()}/energie/{ligne['capteur']}"
    return f"campus/{ligne['zone'].lower()}/eclairage/{ligne['luminaire']}"


def charge(ligne):
    resultat = {}
    for cle, valeur in ligne.items():
        if cle in CHAMPS_ENTIERS:
            resultat[cle] = int(valeur)
        elif cle in CHAMPS_TEXTE:
            resultat[cle] = valeur
        else:
            resultat[cle] = float(valeur)
    return resultat


def instant(ligne):
    return datetime.fromisoformat(ligne["horodatage"].replace("Z", "+00:00"))


# --- Connexion au broker ---------------------------------------------------

class ConnexionMQTT:
    """Client MQTT connecté ET accepté par le broker, qui se reconnecte seul.

    S'utilise avec "with" : connexion à l'entrée du bloc, fermeture propre à la sortie.
    """

    QOS = 1
    DELAI_MAX = 30            # secondes entre deux essais de connexion, au plus
    ATTENTE_CONNACK = 30      # secondes pour obtenir l'accord du broker
    ATTENTE_PUBLICATION = 10  # secondes pour obtenir l'accusé de réception (PUBACK)

    def __init__(self, hote, port, client_id="", utilisateur=None, mot_de_passe=None):
        import paho.mqtt.client as mqtt  # import local : inutile en mode --simulation

        self.hote = hote
        self.port = port
        self.accepte = threading.Event()

        self.client = mqtt.Client(mqtt.CallbackAPIVersion.VERSION2, client_id=client_id)
        if utilisateur:
            self.client.username_pw_set(utilisateur, mot_de_passe)
        self.client.reconnect_delay_set(min_delay=1, max_delay=self.DELAI_MAX)
        self.client.on_connect = self._on_connect
        self.client.on_disconnect = self._on_disconnect

    def __enter__(self):
        self.connecter()
        return self

    def __exit__(self, type_exc, exc, trace):
        self.fermer()
        return False

    def _on_connect(self, client, userdata, flags, reason_code, properties):
        if reason_code.is_failure:
            journal.error("connexion refusée par le broker : %s", reason_code)
        else:
            journal.info("connecté au broker %s:%s", self.hote, self.port)
            self.accepte.set()

    def _on_disconnect(self, client, userdata, flags, reason_code, properties):
        self.accepte.clear()
        if reason_code.is_failure:
            journal.warning("connexion perdue (%s), reconnexion automatique", reason_code)
        else:
            journal.info("déconnecté du broker")

    def connecter(self):
        delai = 1
        while True:
            try:
                self.client.connect(self.hote, self.port, keepalive=60)
                break
            except OSError as e:
                journal.warning("broker injoignable (%s), nouvel essai dans %s s", e, delai)
                time.sleep(delai)
                delai = min(delai * 2, self.DELAI_MAX)

        self.client.loop_start()
        if not self.accepte.wait(timeout=self.ATTENTE_CONNACK):
            self.client.loop_stop()
            raise SystemExit(f"pas de connexion après {self.ATTENTE_CONNACK} s : "
                             "vérifier MQTT_HOST, MQTT_USER et MQTT_PASSWORD")

    def publier(self, sujet, message):
        """Publie en QoS 1 et recommence tant que le broker n'a pas accusé réception.

        Un éventuel doublon est sans effet : l'écriture dans InfluxDB est idempotente.
        """
        signale = False
        while True:
            if self.client.is_connected():
                info = self.client.publish(sujet, message, qos=self.QOS)
                try:
                    info.wait_for_publish(timeout=self.ATTENTE_PUBLICATION)
                    if info.is_published():
                        if signale:
                            journal.info("publication reprise")
                        return
                except RuntimeError:
                    pass
            if not signale:
                journal.warning("broker indisponible, la mesure sera renvoyée après reconnexion")
                signale = True
            time.sleep(1)

    def fermer(self):
        self.client.loop_stop()
        self.client.disconnect()


# --- Rejeu du fichier ------------------------------------------------------

class Rejeu:
    """Publie les mesures d'un capteur à leur heure. Ne connaît pas MQTT."""

    def __init__(self, fichier, vitesse, publier, capteur=None, depart=None):
        self.fichier = fichier
        self.vitesse = vitesse
        self.publier = publier
        self.capteur = capteur
        self.depart = depart
        self.envoyes = 0

    def executer(self):
        with open(self.fichier, newline="", encoding="utf-8") as f:
            lignes = list(csv.DictReader(f))
        if not lignes:
            journal.warning("fichier vide : %s", self.fichier)
            return 0

        # Origine = première mesure du FICHIER (pas du capteur) : tous les conteneurs
        # calculent la même heure d'envoi pour un même horodatage, même si un capteur
        # est muet au début du fichier.
        origine = instant(lignes[0])
        a_rejouer = [l for l in lignes if self.capteur is None or l.get("capteur") == self.capteur]
        if not a_rejouer:
            raise SystemExit(f"aucune mesure pour le capteur {self.capteur} dans {self.fichier}")
        journal.info("%d mesures à rejouer (de %s à %s)", len(a_rejouer),
                     a_rejouer[0]["horodatage"], a_rejouer[-1]["horodatage"])

        depart = self.depart or time.time()
        for ligne in a_rejouer:
            self._attendre_son_tour(depart, origine, instant(ligne))
            self.publier(sujet(ligne), json.dumps(charge(ligne)))
            self.envoyes += 1
            if self.envoyes == 1 or self.envoyes % 50 == 0:
                journal.info("%d messages envoyés (temps des données : %s)",
                             self.envoyes, ligne["horodatage"])
        return self.envoyes

    def _attendre_son_tour(self, depart, origine, moment):
        """Dort jusqu'à l'heure d'envoi, calculée depuis le départ commun (pas de dérive,
        rattrapage automatique après une coupure)."""
        if self.vitesse <= 0:
            return
        attente = depart + (moment - origine).total_seconds() / self.vitesse - time.time()
        if attente > 0:
            time.sleep(attente)


# --- Point d'entrée --------------------------------------------------------

def lire_arguments():
    depart = os.environ.get("DEPART")
    p = argparse.ArgumentParser(description="Rejeu d'un capteur vers MQTT (format officiel)")
    p.add_argument("--fichier", default=os.environ.get("FICHIER", "/data/donnees.csv"))
    p.add_argument("--capteur", default=os.environ.get("CAPTEUR") or None,
                   help="capteur à rejouer ; absent = tous")
    p.add_argument("--hote", default=os.environ.get("MQTT_HOST", "localhost"))
    p.add_argument("--port", type=int, default=int(os.environ.get("MQTT_PORT", "1883")))
    p.add_argument("--vitesse", type=float, default=float(os.environ.get("VITESSE", "600")),
                   help="600 = 10 min de données par seconde, 1 = temps réel, 0 = sans attente")
    p.add_argument("--depart", type=float, default=float(depart) if depart else None,
                   help="instant de départ commun, en secondes Unix (date +%%s)")
    p.add_argument("--simulation", action="store_true",
                   help="affiche les messages sans se connecter au broker")
    return p.parse_args()


def arret_demande(signum, frame):
    raise KeyboardInterrupt  # "docker stop" (SIGTERM) -> même arrêt propre que Ctrl+C


def main():
    args = lire_arguments()
    logging.basicConfig(
        stream=sys.stderr, level=logging.INFO,
        format=f"%(asctime)s [{args.capteur or 'rejeu'}] %(message)s", datefmt="%H:%M:%S")
    signal.signal(signal.SIGTERM, arret_demande)

    journal.info("démarrage : fichier=%s vitesse=%s depart=%s", args.fichier, args.vitesse,
                 args.depart or "immédiat")
    if not os.path.exists(args.fichier):
        journal.error("fichier introuvable : %s (le service generateur a-t-il tourné ?)", args.fichier)
        sys.exit(1)

    rejeu = Rejeu(args.fichier, args.vitesse, publier=print, capteur=args.capteur, depart=args.depart)
    try:
        if args.simulation:
            rejeu.executer()
        else:
            with ConnexionMQTT(args.hote, args.port, client_id=args.capteur or "rejeu",
                               utilisateur=os.environ.get("MQTT_USER"),
                               mot_de_passe=os.environ.get("MQTT_PASSWORD")) as connexion:
                rejeu.publier = connexion.publier
                rejeu.executer()
    except KeyboardInterrupt:
        journal.info("rejeu interrompu")
    journal.info("terminé : %d messages envoyés", rejeu.envoyes)


if __name__ == "__main__":
    main()
