#!/usr/bin/env bash
# Affiche en direct les alertes publiées sur campus/alertes/# (utilisateur MQTT en lecture seule).
source "$(dirname "$0")/commun.sh"
docker compose exec mosquitto sh -c 'mosquitto_sub -h 127.0.0.1 -u superviseur -P "$MQTT_SUPERVISEUR_PASSWORD" -t "campus/alertes/#" -v'
