# Smart Campus — Éclairage extérieur intelligent

Projet M2 RSA « Réseaux : cloud et Internet des objets » — Université Paris Cité
**Cas d'usage B** (éclairage extérieur) · **Approfondissement B** (intégration et déploiement continus)
Trinôme : Fouad ALLOTI, Chahrazed BOUACIDA, Janis HAMITOUCHE

---

## 1. Description

La plateforme supervise quatre luminaires extérieurs répartis dans deux zones du campus. Elle
reçoit leurs mesures par MQTT (état, puissance, luminosité, toutes les 5 minutes), les vérifie,
les enregistre avec leur horodatage d'origine, les affiche dans un tableau de bord et signale
quatre situations anormales : luminaire **allumé hors de la plage prévue** (18 h – 6 h UTC),
**panne présumée** (allumé mais sans consommation), luminaire **muet** et **valeur impossible**.

Les luminaires sont simulés : `generer_donnees.py` produit un jeu de données propre à la graine de
l'équipe, `rejeu.py` le publie sur le broker comme le feraient de vrais objets.

```text
donnees.csv → rejeu (MQTT) → Mosquitto → Node-RED (validation, détection) → InfluxDB → Grafana
                                              └──────── alertes ───────→ MQTT campus/alertes/#
```

## 2. Architecture

![Architecture](architecture.svg)

### Services

| Service | Rôle | Technologie (version figée) | Ports | Réseaux |
|---|---|---|---|---|
| `mosquitto` | Acquisition : broker MQTT, authentification, ACL | `eclipse-mosquitto:2.0.20` | 1883 → `127.0.0.1:1883` | `reseau_iot` |
| `nodered` | Traitement : décodage, validation, détection, écriture | image du projet, `nodered/node-red:4.0.9-22` | 1880 → `127.0.0.1:1880` | `reseau_iot`, `reseau_donnees` |
| `influxdb` | Stockage : séries temporelles (bucket `eclairage`, 30 j) | `influxdb:2.7.11` | 8086 (non publié) | `reseau_donnees` |
| `grafana` | Visualisation : tableau de bord provisionné | `grafana/grafana:11.4.0` | 3000 → `127.0.0.1:3000` | `reseau_donnees`, `reseau_front` |
| `rejeu` (outil) | Génération du jeu de données, rejeu MQTT, analyse | image du projet, `python:3.12.8-slim`, `paho-mqtt==2.1.0` | — | `reseau_iot` |

### Plan des réseaux

| Réseau | Membres | Rôle |
|---|---|---|
| `reseau_iot` | rejeu, mosquitto, nodered | Transport des messages des objets vers le traitement |
| `reseau_donnees` (`internal: true`) | nodered, influxdb, grafana | Données : aucune route vers l'extérieur, base jamais exposée |
| `reseau_front` | grafana | Publication de l'interface vers l'hôte |

Le broker ne voit jamais la base ; Grafana ne voit jamais le broker. Seuls les ports utiles sont
publiés, et uniquement sur `127.0.0.1` par défaut (`MQTT_BIND` / `GRAFANA_BIND` dans `.env` pour
ouvrir au réseau local).

### Modèle de données (InfluxDB)

| Mesure | Étiquettes (tags) | Champs | Horodatage |
|---|---|---|---|
| `eclairage` | `luminaire`, `zone` | `etat` (entier), `puissance_w`, `luminosite_lux` | instant de la **mesure** |
| `alertes` | `type`, `phase` (`debut`/`fin`), `luminaire`, `zone` | `message`, `nombre`, `valeur`, `duree_min`, `detecte_a` | début (ou fin) de la situation |
| `rejets` | `raison` | `sujet`, `brut` | mesure (valeur impossible) ou réception (message illisible) |

Les écritures sont idempotentes (même série + même instant = même point) : rejouer deux fois le
même fichier ne crée pas de doublons.

### Messages MQTT

- Mesures : `campus/<zone>/eclairage/<luminaire>` (QoS 1), JSON défini dans
  [`docs/Specification_des_donnees.md`](Specification_des_donnees.md).
- Alertes : `campus/alertes/<type>/<luminaire>` (QoS 1), JSON :
  `{"type":"panne","phase":"debut","luminaire":"lum-z1-02","zone":"Z1","horodatage":"…","message":"…"}`.

## 3. Démarrage

Prérequis : une machine avec **Docker** (Engine 24+ et Compose v2). Rien d'autre n'est installé
sur l'hôte : si `python3` est absent, les scripts utilisent un conteneur Python.

```bash
git clone <dépôt> smart-campus && cd smart-campus
./scripts/demarrer.sh 7392         # 7392 = graine de l'équipe ; équivaut à « make demarrer »
```

Le script :
1. crée `.env` à partir de `.env.example` en **générant des secrets aléatoires** propres à la machine ;
2. construit les images du projet et démarre les services (`docker compose up -d --wait`) ;
3. attend que chaque service soit sain (contrôles de santé) puis affiche les adresses.

| Accès | Adresse |
|---|---|
| Tableau de bord | http://localhost:3000 — utilisateur `admin`, mot de passe `GRAFANA_ADMIN_PASSWORD` dans `.env` |
| Santé du traitement | http://localhost:1880/sante |
| Éditeur Node-RED (lecture, démonstration) | http://localhost:1880 si `NODERED_EDITOR=true` |

Sous Windows : utiliser Git Bash ou WSL (`bash scripts/demarrer.sh 7392`), ou les commandes
`docker compose` du § 3.2 directement. Le fichier `.gitattributes` impose des fins de ligne LF :
un script en CRLF empêcherait les conteneurs Linux de démarrer.

### 3.1 Obtenir et rejouer le jeu de données

```bash
./scripts/rejouer.sh --nouveau     # génère donnees/donnees.csv (24 h jusqu'à maintenant), vide la base, rejoue
./scripts/rejouer.sh               # rejoue le fichier existant
./scripts/rejouer.sh --vitesse 0   # sans attente (1 132 messages en ~1 s)
./scripts/ecouter_alertes.sh       # dans un autre terminal : alertes MQTT en direct
```

À la vitesse 600 (par défaut), 24 h de données sont rejouées en ~2 min 30 s. **Générer le fichier
le jour de la démonstration** : ses horodatages sont relatifs à l'instant de génération et le tableau
de bord affiche les 25 dernières heures.

### 3.2 Commandes équivalentes (sans les scripts)

```bash
python3 scripts/init_env.py --graine 7392
docker compose up -d --build --wait
docker compose run --rm --no-deps rejeu python generer_donnees.py --cas eclairage --graine 7392 --sortie /donnees/donnees.csv
docker compose run --rm rejeu        # rejeu x600 (VITESSE dans .env)
docker compose logs -f nodered       # alertes dans le journal
docker compose down                  # arrêt (ajouter -v pour effacer les données)
```

## 4. Détection d'anomalies

### 4.1 Chaîne de traitement

Le nœud « Décodage · validation · détection » de Node-RED appelle la bibliothèque
[`nodered/lib/detection.js`](../nodered/lib/detection.js), indépendante de Node-RED pour pouvoir
être testée :

1. **Validation** : sujet conforme, JSON lisible, six champs présents et typés, horodatage ISO 8601,
   identifiant et zone cohérents avec le sujet. Un message invalide est écarté et journalisé dans
   `rejets` avec sa raison (`json_invalide`, `zone_incoherente`, …).
2. **Détection** : machine à états par luminaire et par type de situation.
3. **Écriture** par lots (200 lignes ou 1 s) vers l'API HTTP d'InfluxDB.

### 4.2 Horloge de référence

Le rejeu accélère le temps : à la vitesse 600, 20 minutes de données passent en 2 secondes.
Une détection d'absence fondée sur l'horloge de la machine déclencherait donc trop tard (x1) ou
jamais (x600). La plateforme utilise **l'horloge des mesures** : un *filigrane* (le plus récent
horodatage reçu, tous luminaires confondus). Un luminaire est déclaré muet quand le filigrane
dépasse sa dernière mesure de plus du seuil. Le résultat est identique quelle que soit la vitesse
du rejeu (vérifié à x0, x600 et dans les tests).

Conséquences assumées :
- si **tous** les luminaires se taisent, le filigrane n'avance plus : c'est une interruption du flux,
  pas la panne d'un luminaire (voir limites) ;
- un recul du temps de plus de 6 h (nouveau rejeu du même fichier) ou un bond en avant supérieur au
  seuil d'absence (nouveau jeu de données) réinitialise l'état de détection, ce qui évite les fausses
  alertes au changement de jeu.

### 4.3 Règles et seuils

| Situation | Règle | Seuil | Début / fin |
|---|---|---|---|
| Luminaire muet | filigrane − dernière mesure ≥ seuil | **20 min** (4 mesures manquées) | début : 1re détection ; fin : retour d'une mesure (durée calculée) |
| Allumé hors plage | `etat = 1` et heure UTC ∈ [6 h, 18 h[ | **2 mesures consécutives** | fin à la 1re mesure normale |
| Panne présumée | `etat = 1` et `puissance_w` < seuil | **10 W**, 2 mesures consécutives | fin à la 1re mesure normale |
| Valeur impossible | `puissance_w` ∉ [0 ; 150] W, `luminosite_lux` ∉ [0 ; 150 000], `etat` ∉ {0, 1} | **150 W** | ponctuelle ; mesure écartée des graphiques |

**Une alerte par situation** : chaque situation a un état (`inactive` → `active` → `inactive`).
L'alerte de début n'est émise qu'au passage à `active`, une alerte de fin est émise au retour à la
normale. Une panne de 15 mesures produit donc une alerte, pas quinze.

### 4.4 Choix des seuils à partir des données

Les seuils viennent de l'observation du jeu de données, pas de valeurs recopiées. L'outil
d'exploration ne connaît pas les anomalies insérées ; il décrit les distributions :

```bash
make analyse     # ou : docker compose run --rm --no-deps rejeu python analyse/explorer_donnees.py /donnees/donnees.csv
```

Observations sur le jeu de l'équipe (graine **7392**, 1 132 mesures, 24 h, généré le 13/12/2026) :

- **Puissance** : deux populations nettement séparées. Allumé : 581 mesures entre 49,5 et 61,0 W
  (médiane 54,9 W, écart-type 1,9 W) ; quasi nulle : 550 mesures entre 0,0 et 0,9 W (luminaires
  éteints). Aucune valeur entre 1 et 49 W. Le seuil de panne doit tomber dans ce vide : **10 W**
  reste à plus de 9 W du bruit d'un luminaire éteint et à près de 40 W du minimum d'un luminaire
  allumé. 12 mesures déclarent `etat=1` sous 10 W : c'est la situation à détecter.
- **Valeur impossible** : maximum « normal » 61,0 W ; une seule mesure le dépasse (9 999 W). Une
  lampe LED de ce type ne peut pas consommer 2,5 fois sa puissance nominale : seuil **150 W**, marge
  large sans masquer une valeur aberrante. Luminosité observée de 75 à ~19 700 lux ; 150 000 lux
  dépasse le plein soleil.
- **Absence** : l'écart entre deux mesures d'un même luminaire vaut **toujours 5 min**, sauf un trou
  de 105 min pour un luminaire. Un seuil de **20 min** (4 mesures manquées) ignore une mesure perdue
  isolée (réseau radio réel) et signale un silence prolongé.
- **Hors plage** : un seul luminaire est allumé hors plage (18 mesures consécutives, 90 min). La
  **confirmation sur 2 mesures** (10 min) filtre un basculement isolé autour de 6 h / 18 h.

Les seuils sont paramétrables dans `docker-compose.yml` (`SEUIL_*`, `CONFIRMATION_*`), donc versionnés.

### 4.5 Où voir les alertes

- tableau de bord : compteurs, journal des alertes (début, fin, durée) et annotations rouges sur les graphiques ;
- MQTT : `campus/alertes/#` (`./scripts/ecouter_alertes.sh`) ;
- base : mesure `alertes` ;
- journal : `docker compose logs nodered | grep ALERTE`.

## 5. Sécurité

| Mesure | Mise en œuvre |
|---|---|
| Accès anonyme au broker refusé | `allow_anonymous false` ; vérifié par la recette (`Connection Refused: not authorised`) |
| Comptes MQTT séparés, moindre privilège | ACL (`mosquitto/acl`) : `rejeu` publie seulement `campus/+/eclairage/+` ; `nodered` lit les mesures et publie `campus/alertes/#` ; `superviseur` lit seulement |
| Aucun mot de passe dans le dépôt | `.env` ignoré par Git, généré par `scripts/init_env.py` (secrets aléatoires de 192 bits) ; `.env.example` ne contient que des marqueurs |
| Secrets hors disque côté broker | fichier de mots de passe haché, généré au démarrage dans un `tmpfs` |
| Identifiants Node-RED | `flows_cred.json` ne contient que `${MQTT_NODERED_USER}` / `${MQTT_NODERED_PASSWORD}` |
| Jetons InfluxDB / Grafana | injectés par variables d'environnement dans le provisionnement |
| Exposition minimale | InfluxDB non publié ; réseau de données `internal` ; ports publiés sur 127.0.0.1 |
| Interfaces d'administration | Grafana : inscription et accès anonyme désactivés ; éditeur Node-RED désactivable (`NODERED_EDITOR=false`), palette verrouillée |
| Historique Git | analyse `gitleaks` de **tout** l'historique à chaque push (pipeline) |

Démonstration rapide :

```bash
docker compose exec mosquitto mosquitto_sub -h 127.0.0.1 -t '#'        # → not authorised
git check-ignore .env && echo ".env ignoré"
```

## 6. Approfondissement B — Intégration et déploiement continus

Pipeline GitHub Actions : [`.github/workflows/ci-cd.yml`](../.github/workflows/ci-cd.yml), déclenché
sur chaque push, pull request et tag `v*`.

| Étape | Ce qui est vérifié | Échec si… |
|---|---|---|
| **qualite** | 16 tests unitaires de la détection, dont un test qui génère 20 jeux (20 graines) et vérifie que chaque anomalie insérée est détectée une fois, sans faux positif ; flux Node-RED et tableau de bord régénérés identiques aux fichiers versionnés ; JSON valides ; **versions figées** (images, pip, actions) ; `shellcheck` ; `docker compose config` | une règle de détection régresse, une image passe en `latest`, la configuration a été modifiée à la main |
| **secrets** | `gitleaks` sur tout l'historique | un mot de passe ou un jeton a été commité, même supprimé ensuite |
| **recette** | sur un runner vierge : génération des secrets, `./scripts/demarrer.sh`, puis `tests/e2e.py` (sécurité MQTT, rejeu, stockage avec horodatage d'origine, détection comparée à la solution du générateur, exécution de **chaque requête du tableau de bord** via Grafana) | la plateforme ne démarre pas ou une étape de bout en bout échoue |
| **publication** | images `nodered` et `rejeu` construites et publiées sur `ghcr.io/<compte>/<dépôt>/…`, étiquetées par commit (`sha-xxxxxxx`), branche et version | (uniquement après une recette réussie, sur `main` ou un tag) |

Déploiement d'une version publiée sur une autre machine, sans reconstruire :

```bash
export IMAGE_PREFIX=ghcr.io/<compte>/<dépôt> IMAGE_TAG=sha-xxxxxxx
docker compose pull nodered rejeu && docker compose up -d --no-build --wait
```

Démonstration en soutenance : ouvrir l'onglet *Actions* du dépôt, montrer un pipeline vert, puis
un pipeline rouge provoqué sur une branche (par exemple `panneSeuilW: 0.1` dans
`nodered/lib/detection.js` → la panne n'est plus détectée et l'étape *qualite* échoue).

## 7. Tests

| Niveau | Commande | Contenu |
|---|---|---|
| Unitaires | `node --test nodered/test/*.test.js` | validation (8 cas de rejet), plage horaire, chaque règle (début, fin, une seule alerte), seuils, doublons, changement de jeu de données, line protocol, 20 jeux générés |
| Bout en bout | `python3 tests/e2e.py` (plateforme démarrée) | voir § 6, étape *recette* |
| Manuel | `./scripts/rejouer.sh --nouveau` puis tableau de bord | vérification visuelle |

Résultat de référence (graine 7392) : 1 132 messages reçus, 1 131 mesures stockées, 1 valeur
impossible écartée, **4 situations détectées**, chacune signalée une seule fois, avec leurs 3 fins
de situation : `lum-z1-02` muet (105 min), `lum-z2-02` en panne présumée (60 min), `lum-z2-01`
allumé hors plage (90 min), `lum-z1-01` valeur impossible (9 999 W).

## 8. Choix techniques et limites

**Choix**
- *Mosquitto / Node-RED / InfluxDB / Grafana* : pile proposée par le sujet, légère, adaptée aux
  séries temporelles ; Node-RED rend la chaîne visible en démonstration.
- *Logique hors de l'éditeur* : la détection est un module JavaScript testé ; le flux et le tableau
  de bord sont générés par script (`nodered/construire_flows.py`, `grafana/construire_dashboard.py`)
  et provisionnés : rien ne se reconstruit à la main.
- *Écriture HTTP directe* vers InfluxDB (sans module de palette) : image Node-RED officielle sans
  dépendance supplémentaire, écriture par lots.
- *Horloge des mesures* pour toutes les règles (voir § 4.2) ; *horodatage d'origine* conservé.
- *Sessions MQTT persistantes, QoS 1* : pas de perte si Node-RED redémarre pendant un rejeu ;
  état de détection persistant (contexte fichier).

**Limites et pistes**
- L'arrêt simultané de tous les luminaires n'est pas détecté par la règle d'absence (filigrane figé) ;
  piste : alerte « flux interrompu » sur l'horloge système, avec un seuil adapté à la vitesse de rejeu.
- Pas de TLS sur MQTT (objet de l'approfondissement D) ; Grafana utilise le jeton administrateur
  InfluxDB : piste, un jeton en lecture seule créé à l'initialisation.
- Seuils fixes : une puissance nominale différente par luminaire demanderait des seuils par
  équipement (inventaire enrichi).
- Plage horaire fixe 18 h – 6 h UTC : un pilotage réel suivrait l'heure locale et le crépuscule
  (la luminosité mesurée le permettrait).
- Les alertes ne sont pas notifiées (courriel, messagerie) ; piste : point de contact Grafana.

## 9. Répartition du travail

Voir [`CONTRIBUTIONS.md`](../CONTRIBUTIONS.md).

## 10. Arborescence

```text
.github/workflows/ci-cd.yml    pipeline CI/CD
.gitattributes                 fins de ligne LF (scripts exécutés dans les conteneurs)
docker-compose.yml             services, réseaux, volumes (versions figées)
.env.example                   modèle de configuration (sans secret)
mosquitto/                     configuration, ACL, script de démarrage (mots de passe en tmpfs)
nodered/                       Dockerfile, settings.js, flows.json, lib/detection.js, tests
grafana/                       provisionnement (source, tableau de bord) + générateur du tableau
rejeu/                         generer_donnees.py, rejeu.py (adapté), Dockerfile
analyse/explorer_donnees.py    statistiques pour le choix des seuils
scripts/                       demarrer.sh, rejouer.sh, ecouter_alertes.sh, init_env.py, verifier_versions.py
tests/e2e.py                   recette de bout en bout
docs/                          schéma d'architecture, spécification des données, déroulé de soutenance
```

## 11. Sources

- Sujet et spécification des données du projet Smart Campus (M2 RSA, Université Paris Cité).
- Documentation Eclipse Mosquitto : `mosquitto.conf(5)`, `mosquitto_passwd(1)` — https://mosquitto.org/documentation/
- Documentation Node-RED (paramètres, contexte, variables d'environnement) — https://nodered.org/docs/
- InfluxDB 2.7 : API d'écriture, line protocol, Flux — https://docs.influxdata.com/influxdb/v2/
- Grafana : provisionnement des sources et tableaux de bord — https://grafana.com/docs/grafana/latest/administration/provisioning/
- Docker Compose : réseaux, contrôles de santé — https://docs.docker.com/compose/
- GitHub Actions et GitHub Container Registry — https://docs.github.com/actions
- gitleaks — https://github.com/gitleaks/gitleaks
