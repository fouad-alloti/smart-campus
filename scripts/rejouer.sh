#!/usr/bin/env bash
# Génère (si besoin) le jeu de données de l'équipe puis le rejoue sur le broker MQTT.
# Usage : ./scripts/rejouer.sh [--nouveau] [--vitesse N]
#   --nouveau : régénère donnees.csv (horodatages relatifs à maintenant), vide la base et
#               réinitialise la détection — à faire le jour de la démonstration.
source "$(dirname "$0")/commun.sh"

NOUVEAU=0
VITESSE="$(valeur_env VITESSE)"; VITESSE="${VITESSE:-600}"
while [ $# -gt 0 ]; do
  case "$1" in
    --nouveau) NOUVEAU=1 ;;
    --vitesse) VITESSE="$2"; shift ;;
    *) echo "option inconnue : $1" >&2; exit 2 ;;
  esac
  shift
done
GRAINE="$(valeur_env GRAINE)"

if [ "$NOUVEAU" = 1 ] || [ ! -s donnees/donnees.csv ]; then
  titre "Génération du jeu de données (cas éclairage, graine $GRAINE)"
  docker compose run --rm --no-deps rejeu python generer_donnees.py \
    --cas eclairage --graine "$GRAINE" --sortie /donnees/donnees.csv
  titre "Remise à zéro de la base et de la détection"
  docker compose exec -T influxdb sh -c 'influx delete --org "$DOCKER_INFLUXDB_INIT_ORG" \
    --token "$DOCKER_INFLUXDB_INIT_ADMIN_TOKEN" --bucket eclairage \
    --start 1970-01-01T00:00:00Z --stop 2100-01-01T00:00:00Z'
  docker compose exec -T nodered node -e "require('http').request({host:'127.0.0.1',port:1880,path:'/reinitialiser',method:'POST'},r=>process.exit(r.statusCode===200?0:1)).end()"
fi

titre "Rejeu à la vitesse x$VITESSE"
docker compose run --rm rejeu python rejeu.py --fichier /donnees/donnees.csv --hote mosquitto --vitesse "$VITESSE"

titre "État de la détection"
docker compose exec -T nodered node -e "require('http').get('http://127.0.0.1:1880/sante',r=>{let d='';r.on('data',c=>d+=c);r.on('end',()=>console.log(JSON.stringify(JSON.parse(d),null,2)))})"
