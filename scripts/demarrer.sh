#!/usr/bin/env bash
# Démarre toute la plateforme en une commande : secrets, images, services, vérifications.
# Usage : ./scripts/demarrer.sh [graine]
source "$(dirname "$0")/commun.sh"

titre "1. Fichier .env (secrets générés localement, jamais versionnés)"
if [ $# -ge 1 ]; then lancer_python scripts/init_env.py --graine "$1"; else lancer_python scripts/init_env.py; fi

titre "2. Construction des images et démarrage des services"
docker compose build
docker compose up -d --wait --wait-timeout 180

titre "3. État des services"
docker compose ps

cat <<FIN

Plateforme démarrée.
  Grafana  : http://localhost:3000   (utilisateur $(valeur_env GRAFANA_ADMIN_USER), mot de passe : GRAFANA_ADMIN_PASSWORD dans .env)
  Node-RED : http://localhost:1880/sante$( [ "$(valeur_env NODERED_EDITOR)" = "true" ] && echo "   (éditeur : http://localhost:1880)")
  MQTT     : localhost:1883 (authentification obligatoire)

Étape suivante : ./scripts/rejouer.sh   (génère le jeu de données si besoin puis le rejoue)
FIN
