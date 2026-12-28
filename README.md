# Smart Campus : supervision de l'éclairage extérieur

[![CI-CD](https://github.com/fouad-alloti/smart-campus/actions/workflows/ci-cd.yml/badge.svg)](https://github.com/fouad-alloti/smart-campus/actions/workflows/ci-cd.yml)

Plateforme IoT qui collecte les mesures de quatre luminaires, détecte les anomalies et les affiche dans un tableau de bord. Elle démarre avec une seule commande et chaque version est testée automatiquement avant la publication des images Docker.

**Technologies** : MQTT (Mosquitto), Node-RED, InfluxDB, Grafana, Docker Compose, GitHub Actions, GHCR, Python, JavaScript

![Tableau de bord Grafana : 4 anomalies détectées sur 24 h de mesures](docs/captures/tableau-de-bord.png)

## Architecture

![Architecture de la plateforme](docs/architecture.png)

| Service | Rôle | Réseaux |
|---|---|---|
| Mosquitto | Reçoit les mesures (MQTT, authentification, ACL) | `reseau_iot` |
| Node-RED | Valide les mesures et détecte les anomalies | `reseau_iot`, `reseau_donnees` |
| InfluxDB | Stocke les séries temporelles pendant 30 jours | `reseau_donnees` |
| Grafana | Affiche le tableau de bord et les alertes | `reseau_donnees`, `reseau_front` |

Le broker n'a pas accès à la base de données, et la base n'est jamais exposée à l'extérieur.

## Ce que la plateforme détecte

| Situation | Règle |
|---|---|
| Luminaire muet | Aucune mesure depuis 20 minutes |
| Panne présumée | Allumé, mais moins de 10 W, sur 2 mesures de suite |
| Allumé hors plage | Allumé entre 6 h et 18 h (UTC), sur 2 mesures de suite |
| Valeur impossible | Par exemple, une puissance supérieure à 150 W |

Sur le jeu de référence (1 132 mesures, 24 h), les 4 anomalies insérées sont détectées, une seule fois chacune.

## Démarrage

Prérequis : Docker Engine 24+ et Compose v2. Sous Windows, utiliser Git Bash ou WSL.

```bash
git clone https://github.com/fouad-alloti/smart-campus.git
cd smart-campus
./scripts/demarrer.sh 7392        # génère les secrets et démarre les services
./scripts/rejouer.sh --nouveau    # génère 24 h de mesures et les rejoue en 2 min 30 environ
```

Tableau de bord : http://localhost:3000 (utilisateur `admin`, mot de passe `GRAFANA_ADMIN_PASSWORD` dans `.env`).

## Pipeline CI/CD

| Étape | Contrôle |
|---|---|
| Qualité | 16 tests unitaires, analyse des scripts, versions figées |
| Secrets | gitleaks sur tout l'historique Git |
| Recette | Déploiement complet sur une machine vierge, puis test de bout en bout |
| Publication | Images Docker sur GHCR, seulement si la recette réussit |

## Sécurité

- Accès anonyme au broker refusé, un compte MQTT par usage, droits limités par ACL
- Secrets aléatoires générés au premier démarrage, jamais versionnés
- Réseau de données isolé (`internal: true`)
- Ports publiés sur `127.0.0.1` par défaut

## Problèmes rencontrés et solutions

- **Le rejeu accélère le temps.** À la vitesse x600, l'horloge de la machine fausserait la détection d'un luminaire muet. La plateforme utilise l'horodatage des mesures : le résultat ne dépend plus de la vitesse.
- **Une panne longue pouvait produire une alerte par mesure.** Chaque situation a un état : une alerte au début, une à la fin.
- **Rejouer un fichier pouvait créer des doublons.** Une même mesure au même instant écrase la précédente dans InfluxDB.

## Limites

- Les luminaires sont simulés, sans réseau radio réel.
- MQTT n'est pas chiffré (pas de TLS).
- Grafana utilise le jeton administrateur d'InfluxDB : un jeton en lecture seule serait préférable.
- Si tous les luminaires s'arrêtent en même temps, la règle d'absence ne le détecte pas.

## Équipe et sources

Projet universitaire réalisé à trois, à parts égales, par Fouad ALLOTI, Chahrazed BOUACIDA et Janis HAMITOUCHE (Master Réseaux et Systèmes Autonomes, Université Paris Cité). Voir [CONTRIBUTIONS.md](CONTRIBUTIONS.md), qui précise aussi l'usage d'un assistant IA.

La spécification des données, le générateur de mesures et le script de rejeu d'origine ont été fournis par l'enseignant.

**Documentation détaillée** : [docs/DOCUMENTATION.md](docs/DOCUMENTATION.md)
