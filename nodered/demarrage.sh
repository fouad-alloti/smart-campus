#!/bin/bash
# Node-RED lit le fichier d'identifiants dans son userDir (/data). Celui du dépôt ne
# contient que des références ${MQTT_NODERED_USER} / ${MQTT_NODERED_PASSWORD} : on le
# recopie à chaque démarrage pour que /data ne diverge jamais de la configuration versionnée.
set -euo pipefail
: "${MQTT_NODERED_USER:?MQTT_NODERED_USER manquant}"
: "${MQTT_NODERED_PASSWORD:?MQTT_NODERED_PASSWORD manquant (voir .env)}"
: "${INFLUX_TOKEN:?INFLUX_TOKEN manquant (voir .env)}"
cp /config/flows_cred.json /data/flows_cred.json
exec /usr/src/node-red/entrypoint.sh "$@"
