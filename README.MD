# Smart Campus — supervision énergétique d'un bâtiment (cas A)

Projet M2 RSA « Réseaux : cloud et Internet des objets », Université Paris Cité.
Soutenance : 16/12/2026. Graine du jeu de données : **8215** (attribuée par l'enseignante).

## Sommaire

1. [Description](#1-description)
2. [Architecture](#2-architecture)
3. [Démarrage](#3-démarrage)
4. [Jeu de données et rejeu](#4-jeu-de-données-et-rejeu)
5. [Détection d'anomalies](#5-détection-danomalies)
6. [Sécurité](#6-sécurité)
7. [Approfondissement : intégration et déploiement continus (option B)](#7-approfondissement--intégration-et-déploiement-continus-option-b)
8. [Tests](#8-tests)
9. [Choix et limites](#9-choix-et-limites)
10. [Répartition du travail](#10-répartition-du-travail)
11. [Sources](#11-sources)

---

## 1. Description

La plateforme supervise la consommation électrique de **trois compteurs** répartis dans **deux bâtiments**
(`cpt-b1-01`, `cpt-b1-02` dans B1 ; `cpt-b2-01` dans B2), avec une mesure de puissance toutes les 5 minutes.

Elle reçoit les mesures par MQTT, les valide, les enregistre avec leur horodatage d'origine, les affiche
dans un tableau de bord et signale trois situations anormales :

| Situation | Détection | Alerte |
|---|---|---|
| **Dépassement de consommation** | puissance au-dessus du seuil propre au capteur | `alertes`, type `depassement`, début et fin |
| **Capteur qui ne répond plus** | aucun message depuis plus de 15 min sur l'horloge des données | `alertes`, type `absence`, début et fin |
| **Valeur impossible** | puissance négative, > 30 000 W, non numérique, champ manquant, sujet incohérent | message rejeté, enregistré dans `rejets` avec sa raison |

Les capteurs sont simulés : un conteneur par capteur rejoue les mesures du fichier produit par le
générateur officiel (`generer_donnees.py`).

## 2. Architecture

### Chaîne de traitement

```mermaid
flowchart LR
    G["generateur<br/>generer_donnees.py<br/>(une fois)"] -->|donnees.csv<br/>volume donnees_capteurs| C1
    G --> C2
    G --> C3
    subgraph B1["réseau batiment-b1"]
        C1["cpt-b1-01"]
        C2["cpt-b1-02"]
    end
    subgraph B2["réseau batiment-b2"]
        C3["cpt-b2-01"]
    end
    C1 -->|"MQTT 1883<br/>campus/b1/energie/…"| M["mosquitto<br/>broker MQTT<br/>authentifié"]
    C2 --> M
    C3 -->|"campus/b2/energie/…"| M
    M -->|"réseau acquisition<br/>campus/+/energie/+"| N["nodered<br/>validation · détection"]
    N -->|"réseau donnees<br/>HTTP 8086"| I[("influxdb<br/>bucket mesures")]
    I -->|Flux| GR["grafana<br/>tableau de bord"]
    U(("navigateur")) -->|3000| GR
```

### Traitement dans Node-RED

```mermaid
flowchart LR
    IN["mqtt in<br/>campus/+/energie/+"] --> V{"Valider"}
    V -->|valide| P["Préparer InfluxDB"] --> OUT[("influxdb out")]
    V -->|valide| D["Détection<br/>seuils + horloge des données"] --> PA["Préparer alerte"] --> OUT
    V -->|rejet| PR["Préparer rejet"] --> OUT
```

### Services

| Service | Rôle | Technologie (version fixée) | Port exposé | Réseaux |
|---|---|---|---|---|
| `generateur` | Produit `donnees.csv` (24 dernières heures) puis s'arrête | `python:3.11-alpine`, script officiel | — | aucun (`network_mode: none`) |
| `cpt-b1-01`, `cpt-b1-02` | Rejouent leurs mesures sur MQTT | même image, `paho-mqtt 2.1.0` | — | `batiment-b1` |
| `cpt-b2-01` | Rejoue ses mesures sur MQTT | même image | — | `batiment-b2` |
| `mosquitto` | Broker MQTT, accès anonyme refusé | `eclipse-mosquitto:2.0.20` | `127.0.0.1:1883` | `batiment-b1`, `batiment-b2`, `acquisition` |
| `nodered` | Validation, stockage, détection, alertes | `nodered/node-red:4.0.5` + `node-red-contrib-influxdb 0.7.0` | `127.0.0.1:1880` | `acquisition`, `donnees` |
| `influxdb` | Base de séries temporelles | `influxdb:2.7.10` | `127.0.0.1:8086` | `donnees` |
| `grafana` | Tableau de bord | `grafana/grafana:11.3.0` | `3000` | `donnees` |

### Plan des réseaux

Chaque réseau ne relie que les services qui doivent se parler :

| Réseau | Membres | Flux |
|---|---|---|
| `batiment-b1` | mosquitto, cpt-b1-01, cpt-b1-02 | MQTT des capteurs de B1 |
| `batiment-b2` | mosquitto, cpt-b2-01 | MQTT du capteur de B2 |
| `acquisition` | mosquitto, nodered | abonnement de Node-RED |
| `donnees` | nodered, influxdb, grafana | écriture et lecture des séries |

Un capteur ne peut donc joindre ni InfluxDB ni Grafana, et les capteurs de B1 ne voient pas celui de B2.

### Données enregistrées (bucket `mesures`)

| Mesure | Champs | Étiquettes | Horodatage |
|---|---|---|---|
| `puissance` | `puissance_w` | `capteur`, `batiment` | instant de la **mesure** (`horodatage` du message) |
| `alertes` | `valeur` (W) | `type` (`depassement`, `absence`), `capteur`, `etat` (`debut`, `fin`) | instant de la situation, sur l'horloge des données |
| `rejets` | `message`, `raison` | `capteur` | instant de la mesure rejetée si lisible |

### Fichiers du dépôt

```text
docker-compose.yaml              plateforme complète
.env.example                     modèle des variables (secrets vides)
Generateur_donnees/              image des capteurs : generer_donnees.py (officiel), rejeu_capteur.py, generer.sh
nodered/                         flows.json, flows_cred.json (références ${VAR} seulement), settings.js
nodered_image/                   image Node-RED avec le module InfluxDB
mosquitto/mosquitto.conf         allow_anonymous false
grafana/provisioning/            source de données et fournisseur de tableaux de bord
grafana/dashboards/              smart-campus.json
scripts/                         init_env.sh, demo.sh, panne.sh, reinitialiser.sh, seuils.py, verifier_images.sh
.github/workflows/               ci.yaml (vérification, publication), secrets.yaml (recherche de secrets)
k8s/, argocd/                    piste d'orchestration (voir section 9)
```

## 3. Démarrage

Prérequis : une machine avec Docker Engine et le plugin Compose v2, `git`, `openssl`.
Aucune autre installation : tout tourne dans des conteneurs.

```bash
git clone https://github.com/CallMeSep/projet_iot.git
cd projet_iot
scripts/init_env.sh              # crée .env et génère des secrets aléatoires
docker compose up -d --build     # construit les images et démarre tout
docker compose ps                # mosquitto et influxdb « healthy », les autres « running »
```

Au premier démarrage, le service `generateur` produit les données des 24 dernières heures, puis les trois
capteurs les rejouent à la vitesse 600 (24 h de données en 2 min 24 s).

| Interface | Adresse | Identifiants |
|---|---|---|
| Grafana | http://localhost:3000 → *Smart Campus — énergie* | `GRAFANA_ADMIN_USER` / `GRAFANA_ADMIN_PASSWORD` du `.env` |
| Node-RED | http://localhost:1880 | — (accessible depuis la machine locale uniquement) |
| InfluxDB | http://localhost:8086 | `INFLUXDB_USER` / `INFLUXDB_PASSWORD` du `.env` |

Aucune configuration manuelle n'est nécessaire :

- le **tableau de bord** et la **source de données** Grafana sont provisionnés depuis `grafana/` ;
- les **flux Node-RED** sont lus depuis `nodered/flows.json` ;
- les **identifiants** de Node-RED (MQTT, jeton InfluxDB) sont des références `${VAR}` résolues au démarrage ;
- le fichier de mots de passe de **Mosquitto** est généré au démarrage à partir du `.env`.

### Commandes utiles

| Besoin | Commande |
|---|---|
| Repartir de zéro (nouvelles données, base vidée, rejeu relancé) | `scripts/reinitialiser.sh [VITESSE]` |
| Démonstration commentée, étape par étape | `scripts/demo.sh [VITESSE]` (défaut 300) |
| Simuler la panne d'un capteur | `scripts/panne.sh [reseau\|arret\|gel] [capteur] [durée_s]` |
| Recalculer les seuils | voir [section 5](#choix-des-seuils) |
| Arrêter | `docker compose down` (les données restent dans les volumes) |
| Tout effacer | `docker compose down -v` |

> Le jeton InfluxDB est enregistré dans le volume au premier démarrage. Si vous régénérez le `.env`
> (`scripts/init_env.sh --force`), supprimez aussi les volumes avec `docker compose down -v`.

## 4. Jeu de données et rejeu

### Obtention du jeu de données

Le générateur officiel est utilisé **sans modification** (`Generateur_donnees/generer_donnees.py`) :

```bash
python generer_donnees.py --cas energie --graine 8215 --sortie /data/donnees.csv --solution
```

Le service `generateur` l'exécute au démarrage (`generer.sh`) et écrit le fichier dans le volume
`donnees_capteurs`, monté en lecture seule par les capteurs. Un fichier existant est conservé, pour qu'un
capteur qui redémarre relise le même fichier ; `REGENERER=1` (utilisé par `reinitialiser.sh`) le remplace.
Les horodatages sont relatifs à l'instant de génération : régénérer le jour de la démonstration place les
mesures dans les 24 dernières heures.

Pour obtenir le fichier hors de la plateforme :

```bash
docker compose run --rm --no-deps cpt-b1-01 cat /data/donnees.csv > donnees.csv
```

Graine 8215 : 840 mesures, avec les anomalies suivantes (dates relatives à la génération) :

| Anomalie | Capteur | Détail |
|---|---|---|
| Pic de consommation | cpt-b1-01 | 3 mesures à +7045 W (8544 à 8644 W) |
| Capteur muet | cpt-b2-01 | 2 h sans mesure |
| Valeur aberrante | cpt-b1-02 | -500 W |

### Rejeu

`rejeu_capteur.py` est une adaptation du `rejeu.py` fourni : **même sujet, même contenu JSON, même facteur
de vitesse**.

- Sujet : `campus/<batiment en minuscules>/energie/<capteur>`, par exemple `campus/b1/energie/cpt-b1-01`.
- Contenu : `{"horodatage": "2026-12-10T16:51:00Z", "capteur": "cpt-b1-01", "batiment": "B1", "puissance_w": 8605.0}`.

Les différences avec le script fourni :

| Ajout | Raison |
|---|---|
| Un conteneur par capteur (`CAPTEUR=cpt-b1-01`) | se rapproche d'objets indépendants ; permet d'en couper un seul |
| Attente de l'accusé de connexion (CONNACK), reconnexion avec délai croissant | au démarrage, le broker peut ne pas être prêt |
| Publication QoS 1 avec attente du PUBACK et renvoi | aucune mesure perdue pendant une coupure réseau |
| Départ commun `DEPART` et origine commune (premier horodatage du fichier) | les trois capteurs restent synchronisés |
| Configuration par variables d'environnement | `FICHIER`, `MQTT_HOST`, `MQTT_PORT`, `MQTT_USER`, `MQTT_PASSWORD`, `VITESSE`, `DEPART` |

`VITESSE` : 600 = 10 min de données par seconde (défaut), 300 = 24 h en 4 min 48 s (démonstration),
1 = temps réel, 0 = sans attente. Hors plateforme, le script s'utilise comme l'original :

```bash
CAPTEUR=cpt-b1-01 python3 rejeu_capteur.py --fichier donnees.csv --vitesse 0 --simulation
```

## 5. Détection d'anomalies

La détection est faite dans Node-RED (nœuds *Valider* et *Détection*). Une alerte est émise **une fois au
début et une fois à la fin** de chaque situation, jamais à chaque mesure anormale.

### Horloge de référence

Le rejeu accélère le temps : à la vitesse 600, 15 min de données passent en 1,5 s. Une absence mesurée
sur l'horloge de la machine n'aurait donc pas de sens. La détection utilise **l'horloge des données** :
l'horodatage le plus récent reçu, tous capteurs confondus. Elle ne recule jamais.

- Un capteur est **absent** quand son dernier contact date de plus de **15 min** sur cette horloge.
- L'absence **prend fin** au premier message reçu du capteur, et la fin est datée à ce retour.
- Le comportement est identique quelle que soit la vitesse de rejeu, et le même qu'en temps réel.

Conséquence : si **tous** les capteurs se taisent, l'horloge s'arrête et aucune absence n'est détectée.
Avec plusieurs capteurs, ce cas correspond à une panne du broker ou de la chaîne d'acquisition, qui
relève d'une supervision d'infrastructure (voir section 9).

### Choix du délai d'absence : 15 min

Les capteurs mesurent toutes les 5 min. 15 min correspondent à **trois mesures manquées** consécutives :
une mesure perdue ou retardée ne déclenche pas d'alerte, et le silence du capteur muet (90 à 150 min selon
la graine, 2 h pour la graine 8215) est détecté au bout de 15 min.

### Choix des seuils

Les seuils sont déduits des données de la graine 8215 avec `scripts/seuils.py`, un seuil par capteur :

1. on écarte les valeurs impossibles (< 0 W ou > 30 000 W), qui sont rejetées par la validation ;
2. on calcule le **95ᵉ centile (P95)** des mesures du capteur : la consommation haute normale (milieu de
   journée). Le pic ne représente que 3 mesures sur 288 (1 %) et ne déplace presque pas le P95, alors
   qu'il fixerait le maximum ;
3. on ajoute **15 % de marge** ;
4. on arrondit à la centaine supérieure : `seuil = ⌈1,15 × P95 / 100⌉ × 100`.

| Capteur | Médiane | P95 | Maximum normal | **Seuil** | Mesures au-dessus du seuil |
|---|---|---|---|---|---|
| cpt-b1-01 | 862 W | 3673 W | 3873 W | **4300 W** | le pic seulement (3 mesures, 8544 à 8644 W) |
| cpt-b1-02 | 644 W | 2615 W | 2834 W | **3100 W** | aucune |
| cpt-b2-01 | 1545 W | 4795 W | 5009 W | **5600 W** | aucune |

Un seuil commun ne conviendrait pas : la médiane de cpt-b2-01 est 2,4 fois celle de cpt-b1-02. La règle
« moyenne + 3 écarts-types » a été écartée : la consommation a deux régimes (nuit basse, jour haut) et
l'écart-type ne représente aucun des deux.

La règle a été vérifiée sur 300 graines : aucune fausse alerte, aucun pic manqué, et au moins 427 W
d'écart entre le maximum normal et le seuil. Pour une autre graine :

```bash
docker compose run --rm --no-deps cpt-b1-01 cat /data/donnees.csv > /tmp/donnees.csv
python3 scripts/seuils.py /tmp/donnees.csv     # affiche le bloc SEUILS à coller dans le nœud Détection
```

### Valeurs impossibles

Le nœud *Valider* rejette un message si :

- un champ manque (`horodatage`, `capteur`, `batiment`, `puissance_w`) ;
- la puissance n'est pas un nombre, est négative, ou dépasse **30 000 W**. Cette borne physique est le
  double du plus fort pic observé (moins de 15 000 W) ; elle rejette les valeurs aberrantes de 99 999 W ;
- l'horodatage est illisible ;
- le sujet ne correspond pas au contenu (un capteur de B1 qui publierait sur `campus/b2/…`).

Le message rejeté n'est pas stocké avec les mesures ; il est enregistré dans `rejets` avec sa raison.

### Tableau de bord

Le tableau de bord *Smart Campus — énergie* (UTC, 24 dernières heures, rafraîchi toutes les 30 s) contient
14 panneaux :

- **Indicateurs** : heure des données, nombre d'alertes, puissance moyenne par bâtiment, dernière valeur
  par capteur (« Hors ligne » en cas d'absence).
- **Évolution** : état des capteurs (normal, dépassement, absence), puissance par capteur, consommation
  totale du campus et par bâtiment, énergie consommée (kWh), profil moyen par heure.
- **Alertes et qualité** : dépassements par capteur, journal des alertes, trous dans les mesures, messages
  rejetés.

## 6. Sécurité

| Mesure | Mise en œuvre |
|---|---|
| Accès anonyme au broker refusé | `allow_anonymous false` ; trois comptes distincts : capteurs, Node-RED, healthcheck |
| Aucun secret dans le dépôt | secrets dans `.env` (ignoré par Git), générés par `scripts/init_env.sh` ; `.env.example` ne contient que les noms |
| Identifiants Node-RED | `flows_cred.json` ne contient que des références `${VAR}` (`credentialSecret: false`) : rien à chiffrer, rien à saisir |
| Mots de passe Mosquitto | fichier généré au démarrage dans le conteneur (`/tmp/passwd`), jamais écrit dans le dépôt ni dans l'image |
| Aucun secret dans les images | pas de `ENV`/`ARG` de mot de passe dans les Dockerfiles, vérifié par la CI |
| Exposition minimale | 1883, 1880 et 8086 sur `127.0.0.1` uniquement ; seul Grafana (3000) est exposé ; réseaux séparés par rôle |
| Moindre privilège | capteurs : utilisateur non root, fichier de données monté en lecture seule, limites CPU et mémoire ; générateur sans réseau |
| Contrôle automatique | workflow `secrets.yaml` : gitleaks sur tout l'historique de toutes les branches, fichiers interdits (`.env`, clés, configuration runtime Node-RED), `flows_cred.json`, valeurs en dur, `.env.example` |

Vérifier que l'accès anonyme est refusé :

```bash
docker compose exec mosquitto mosquitto_sub -t 'campus/#' -C 1 -W 3
# Connection error: Connection Refused: not authorised.
```

**Incident corrigé.** Un fichier `.env` avait été commité au début du projet. Les secrets ont été changés,
puis l'historique a été réécrit avec `git filter-repo` (retrait de `.env` et de
`nodered/.config.runtime.json`) et publié dans un dépôt neuf. Gitleaks ne trouve plus aucun secret dans
l'historique, et le workflow `secrets.yaml` empêche que cela se reproduise.

## 7. Approfondissement : intégration et déploiement continus (option B)

Deux workflows GitHub Actions s'exécutent à chaque push et à chaque pull request. La branche `main` est
protégée : toute modification passe par une pull request dont les vérifications doivent réussir.

```mermaid
flowchart LR
    PR["push / pull request"] --> S["secrets<br/>gitleaks + contrôles"]
    PR --> V["verifier"]
    V --> V1["Compose valide"] --> V2["versions d'images fixées"] --> V3["construction des images"] --> V4["génération + rejeu des 3 capteurs"]
    V4 -->|"push sur main"| P["publier_image_compteur<br/>ghcr.io/callmesep/smart-campus-compteur<br/>:sha court et :main"]
```

| Job | Contrôles |
|---|---|
| `secrets` / `scanner` | gitleaks sur tout l'historique, fichiers sensibles jamais commités, identifiants Node-RED, secrets en dur, `.env.example` vide ; relancé chaque lundi |
| `verifier` | `.env` de test à partir de `.env.example`, `docker compose config`, `verifier_images.sh` (aucune image sans version ou en `latest`), `docker compose build`, génération des données avec le script officiel, puis rejeu en simulation de chaque capteur |
| `publier_image_compteur` | sur `main` uniquement, après `verifier` : publication de l'image des capteurs sur GitHub Container Registry, étiquetée par le commit (traçable) et `main` |

Démonstration : ouvrir une pull request, montrer les vérifications, puis l'image publiée dans
*Packages*. Un commit contenant un mot de passe en dur ou un `.env` fait échouer `secrets`.

## 8. Tests

| Test | Méthode | Résultat |
|---|---|---|
| Démarrage complet | `docker compose up -d --build`, puis `docker compose ps` | tous les services démarrés, healthchecks verts |
| Communication entre services | logs : capteurs connectés, Node-RED « Connected to broker », mesures dans InfluxDB | OK |
| Accès anonyme | `mosquitto_sub` sans identifiants | refusé (`not authorised`) |
| Format des messages | `mosquitto_sub -v` avec le compte Node-RED | sujet et JSON conformes à la spécification |
| Détection (graine 8215) | rejeu complet, comparaison avec les anomalies affichées par le générateur | dépassement de cpt-b1-01, absence de cpt-b2-01, rejet de -500 W |
| Une alerte par situation | journal des alertes | un début et une fin par situation |
| Seuils | `seuils.py` sur 300 graines | 0 fausse alerte, 0 pic manqué, marge ≥ 427 W |
| Fonctions Node-RED | exécution hors Node-RED sur 842 messages rejoués et des messages pièges (99 999 W, mauvais sujet, champ manquant) | alertes attendues exactement, pièges rejetés |
| Coupure réseau d'un capteur | `scripts/panne.sh reseau cpt-b1-02 20` | absence détectée, reconnexion, mesures en retard renvoyées sans perte |
| Arrêt d'un capteur | `scripts/panne.sh arret cpt-b1-01 30` | absence détectée, trou visible dans « Trous dans les mesures » |
| Coupure du broker pendant le rejeu | `docker compose restart mosquitto` | reconnexion automatique des capteurs et de Node-RED |
| Secrets | workflow `secrets.yaml`, gitleaks sur l'historique réécrit | aucun secret |
| Recette depuis une machine propre | clone sur une VM neuve, `init_env.sh`, `docker compose up -d --build`, `demo.sh` | *à compléter : date et résultat* |

## 9. Choix et limites

### Choix

| Choix | Justification |
|---|---|
| Mosquitto, Node-RED, InfluxDB, Grafana | solution proposée par l'énoncé ; chaque brique est standard dans son rôle |
| InfluxDB plutôt qu'une base relationnelle | séries horodatées, requêtes par fenêtre de temps, horodatage d'origine conservé nativement |
| Un conteneur par capteur | isole chaque objet simulé ; permet de couper un seul capteur ou de le placer sur le réseau de son bâtiment |
| Générateur au démarrage, pas dans l'image | les données doivent couvrir les 24 dernières heures au moment du test |
| Horloge des données | seule horloge correcte quand le temps est accéléré (section 5) |
| Seuil par capteur au P95 | consommations de niveaux différents ; robuste au pic lui-même (section 5) |
| QoS 1 et renvoi côté capteur | aucune mesure perdue lors d'une coupure réseau courte |
| Identifiants Node-RED par variables d'environnement | redéploiement sans saisie manuelle, aucun secret dans le dépôt |

### Limites

- **Seuils sur une seule journée** : en exploitation réelle, il faudrait les calculer sur plusieurs
  semaines, et séparément pour le jour et la nuit, pour détecter aussi une consommation nocturne anormale.
- **Panne générale** : si tous les capteurs se taisent, l'horloge des données s'arrête et aucune absence
  n'est signalée (section 5).
- **État de la détection en mémoire** : l'état des capteurs est conservé dans le contexte de Node-RED. Un
  redémarrage de Node-RED le réinitialise ; une situation en cours n'aurait alors pas d'alerte de fin.
- **Messages pendant un redémarrage du broker** : sans persistance Mosquitto ni session MQTT durable côté
  Node-RED, un message peut être perdu pendant le redémarrage du broker (1 sur 842 lors d'un test).
- **Pas de TLS** : MQTT et HTTP circulent en clair sur les réseaux Docker internes. Grafana est exposé sur
  le port 3000 sans HTTPS.
- **Orchestration incomplète** : `k8s/` et `argocd/` déploient le broker et un seul capteur sur k3d via
  Argo CD. Ce broker accepte encore l'accès anonyme, et le traitement, le stockage et la visualisation
  n'y sont pas déployés.

### Pistes d'amélioration

TLS sur MQTT avec certificats (option D), persistance Mosquitto et session durable, état de la détection
persisté dans InfluxDB, supervision de l'infrastructure (option E) pour signaler une panne générale,
déploiement complet sur Kubernetes avec des secrets Kubernetes.

## 10. Répartition du travail

Voir [CONTRIBUTIONS.md](CONTRIBUTIONS.md).

## 11. Sources

- Spécification des données et ressources fournies (`Specification_des_donnees.md`, `generer_donnees.py`, `rejeu.py`).
- [Mosquitto : configuration et authentification](https://mosquitto.org/man/mosquitto-conf-5.html)
- [Eclipse Paho MQTT Python](https://eclipse.dev/paho/files/paho.mqtt.python/html/)
- [Node-RED : variables d'environnement](https://nodered.org/docs/user-guide/environment-variables)
- [Node-RED : fichier de configuration (credentialSecret)](https://nodered.org/docs/user-guide/runtime/settings-file)
- [node-red-contrib-influxdb](https://flows.nodered.org/node/node-red-contrib-influxdb)
- [InfluxDB 2.7 : image Docker et initialisation](https://docs.influxdata.com/influxdb/v2/install/use-docker-compose/)
- [Grafana : provisioning](https://grafana.com/docs/grafana/latest/administration/provisioning/)
- [Docker Compose : référence du fichier](https://docs.docker.com/reference/compose-file/)
- [GitHub Actions](https://docs.github.com/actions) et [GitHub Container Registry](https://docs.github.com/packages/working-with-a-github-packages-registry/working-with-the-container-registry)
- [Gitleaks](https://github.com/gitleaks/gitleaks) et [git filter-repo](https://github.com/newren/git-filter-repo)