# shellcheck shell=bash
# Fonctions partagées par les scripts (source ./scripts/commun.sh)
set -euo pipefail
cd "$(dirname "${BASH_SOURCE[0]}")/.."

# Git Bash (Windows) transforme les arguments commençant par « / » en chemins Windows
# (/donnees/donnees.csv -> C:/Program Files/Git/donnees/...) : on désactive cette conversion.
export MSYS_NO_PATHCONV=1

# Python de l'hôte s'il fonctionne vraiment (sous Windows, « python3 » peut n'être qu'un
# raccourci vers le Microsoft Store), sinon un conteneur Python (machine avec Docker seulement).
lancer_python() {
  local py
  for py in python3 python; do
    if command -v "$py" >/dev/null 2>&1 && "$py" -c "import sys" >/dev/null 2>&1; then
      "$py" "$@"
      return
    fi
  done
  {
    docker run --rm -u "$(id -u):$(id -g)" -e HOST_UID="$(id -u)" -e HOST_GID="$(id -g)" \
      -v "$PWD":/w -w /w python:3.12.8-slim python "$@"
  }
}

valeur_env() { grep -E "^$1=" .env | head -1 | cut -d= -f2- | tr -d "\r"; }

titre() { printf '\n\033[1;34m== %s ==\033[0m\n' "$*"; }
