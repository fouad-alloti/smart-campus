#!/usr/bin/env python3
"""Vérifie que toutes les versions sont figées (contrainte du sujet) :
images Docker (compose + Dockerfile), dépendances pip, actions GitHub."""
import re
import sys
from pathlib import Path

RACINE = Path(__file__).resolve().parent.parent
erreurs = []

def tag_ok(ref):
    if "${" in ref:                     # images construites par le projet (préfixe/tag paramétrés)
        return True
    m = re.match(r"^[\w./-]+:([\w.-]+)$", ref)
    return bool(m) and m.group(1) not in {"latest", "stable", "edge", "main"}

for f in [RACINE / "docker-compose.yml"]:
    for n, l in enumerate(f.read_text(encoding="utf-8").splitlines(), 1):
        m = re.match(r"^\s*image:\s*(\S+)", l)
        if m and not tag_ok(m.group(1)):
            erreurs.append(f"{f.name}:{n} image non figée : {m.group(1)}")

for f in RACINE.rglob("Dockerfile"):
    for n, l in enumerate(f.read_text(encoding="utf-8").splitlines(), 1):
        m = re.match(r"^FROM\s+(\S+)", l)
        if m and not tag_ok(m.group(1)):
            erreurs.append(f"{f.relative_to(RACINE)}:{n} image de base non figée : {m.group(1)}")
        for paquet in re.findall(r"pip install[^\n]*?((?:[\w-]+)(?:[<>=!~]=?[\w.]+)?)\s*$", l):
            if "==" not in paquet:
                erreurs.append(f"{f.relative_to(RACINE)}:{n} dépendance pip non figée : {paquet}")

for f in (RACINE / ".github" / "workflows").glob("*.yml"):
    for n, l in enumerate(f.read_text(encoding="utf-8").splitlines(), 1):
        m = re.search(r"uses:\s*(\S+)", l)
        if m and not re.search(r"@(v\d+(\.\d+)*|[0-9a-f]{40})$", m.group(1)):
            erreurs.append(f"{f.relative_to(RACINE)}:{n} action non figée : {m.group(1)}")
        for img in re.findall(r"docker run[^\n]*?\s([\w./-]+/[\w.-]+:[\w.-]+)", l):
            if not tag_ok(img):
                erreurs.append(f"{f.relative_to(RACINE)}:{n} image non figée : {img}")

if erreurs:
    print("\n".join(erreurs))
    sys.exit(1)
print("Toutes les versions sont figées.")
