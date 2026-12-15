#!/usr/bin/env python3
"""Crée (ou complète) le fichier .env à partir de .env.example en générant des secrets aléatoires.

- n'écrase jamais une valeur déjà présente dans .env ;
- remplace chaque __GENERER__ par un secret propre à la machine (48 caractères hexadécimaux) ;
- renseigne HOST_UID / HOST_GID (propriétaire des fichiers créés par le conteneur de rejeu).

Usage : python scripts/init_env.py [--graine 123]
"""
import argparse
import os
import secrets
from pathlib import Path

RACINE = Path(__file__).resolve().parent.parent
EXEMPLE, ENV = RACINE / ".env.example", RACINE / ".env"


def lire(fichier):
    valeurs = {}
    if fichier.exists():
        for ligne in fichier.read_text(encoding="utf-8").splitlines():
            if ligne.strip() and not ligne.lstrip().startswith("#") and "=" in ligne:
                cle, val = ligne.split("=", 1)
                valeurs[cle.strip()] = val.strip()
    return valeurs


def main():
    p = argparse.ArgumentParser()
    p.add_argument("--graine", type=int, help="graine fournie par l'enseignant")
    args = p.parse_args()

    existant = lire(ENV)
    sortie, ajoutes = [], []
    for ligne in EXEMPLE.read_text(encoding="utf-8").splitlines():
        if not ligne.strip() or ligne.lstrip().startswith("#") or "=" not in ligne:
            sortie.append(ligne)
            continue
        cle, defaut = (x.strip() for x in ligne.split("=", 1))
        if cle in existant:
            val = existant[cle]
        else:
            ajoutes.append(cle)
            if defaut == "__GENERER__":
                val = secrets.token_hex(24)
            elif cle == "HOST_UID":
                val = os.environ.get("HOST_UID") or (str(os.getuid()) if hasattr(os, "getuid") else defaut)
            elif cle == "HOST_GID":
                val = os.environ.get("HOST_GID") or (str(os.getgid()) if hasattr(os, "getgid") else defaut)
            else:
                val = defaut
        if cle == "GRAINE" and args.graine is not None:
            val = str(args.graine)
        sortie.append(f"{cle}={val}")
    # variables ajoutées à la main dans .env : conservées
    for cle, val in existant.items():
        if not any(l.startswith(f"{cle}=") for l in sortie):
            sortie.append(f"{cle}={val}")

    ENV.write_text("\n".join(sortie) + "\n", encoding="utf-8", newline="\n")  # LF même sous Windows
    try:
        os.chmod(ENV, 0o600)
    except OSError:
        pass
    print(f".env prêt ({'créé' if not existant else 'complété'} ; {len(ajoutes)} variable(s) ajoutée(s)).")


if __name__ == "__main__":
    main()
