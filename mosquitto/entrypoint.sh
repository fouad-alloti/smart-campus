#!/bin/sh
# Génère le fichier de mots de passe (haché) et l'ACL dans un tmpfs à chaque démarrage,
# puis lance Mosquitto. Les mots de passe ne sont jamais stockés dans le dépôt.
set -eu
: "${MQTT_REJEU_PASSWORD:?MQTT_REJEU_PASSWORD manquant (voir .env)}"
: "${MQTT_NODERED_PASSWORD:?MQTT_NODERED_PASSWORD manquant (voir .env)}"
: "${MQTT_SUPERVISEUR_PASSWORD:?MQTT_SUPERVISEUR_PASSWORD manquant (voir .env)}"

AUTH=/mosquitto/auth
umask 077
mosquitto_passwd -c -b "$AUTH/passwd" rejeu "$MQTT_REJEU_PASSWORD"
mosquitto_passwd -b "$AUTH/passwd" nodered "$MQTT_NODERED_PASSWORD"
mosquitto_passwd -b "$AUTH/passwd" superviseur "$MQTT_SUPERVISEUR_PASSWORD"
cp /mosquitto/config/acl "$AUTH/acl"
chown -R mosquitto:mosquitto "$AUTH" /mosquitto/data
chmod 0700 "$AUTH"
chmod 0600 "$AUTH/passwd" "$AUTH/acl"

exec /usr/sbin/mosquitto -c /mosquitto/config/mosquitto.conf
