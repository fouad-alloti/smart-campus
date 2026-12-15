#!/usr/bin/env python3
"""Exploration du jeu de données (cas B — éclairage) pour justifier les seuils d'alerte.

Le script ne connaît PAS les anomalies insérées : il décrit les données telles
qu'elles arrivent (distributions, écarts entre mesures, extrêmes) et en déduit
des seuils raisonnables. Les seuils retenus dans la plateforme sont reportés
dans docker-compose.yml (service nodered) et justifiés dans le README.

Usage :
  python analyse/explorer_donnees.py donnees/donnees.csv
  docker compose run --rm rejeu python /app/analyse/explorer_donnees.py /donnees/donnees.csv
"""
import csv
import statistics
import sys
from collections import Counter, defaultdict
from datetime import datetime

PLAGE = (18, 6)


def prevu_allume(t):
    return t.hour >= PLAGE[0] or t.hour < PLAGE[1]


def quantiles(valeurs, qs=(0.0, 0.01, 0.5, 0.99, 1.0)):
    v = sorted(valeurs)
    if not v:
        return {}
    return {q: v[min(len(v) - 1, int(q * (len(v) - 1)))] for q in qs}


def fmt(qd):
    return "  ".join(f"q{int(q * 100):>3}={val:>9.1f}" for q, val in qd.items())


def main(chemin):
    with open(chemin, newline="", encoding="utf-8") as f:
        lignes = list(csv.DictReader(f))
    print(f"{len(lignes)} mesures lues dans {chemin}\n")

    par_lum = defaultdict(list)
    for l in lignes:
        l["t"] = datetime.strptime(l["horodatage"], "%Y-%m-%dT%H:%M:%SZ")
        l["etat"] = int(l["etat"])
        l["puissance_w"] = float(l["puissance_w"])
        l["luminosite_lux"] = float(l["luminosite_lux"])
        par_lum[l["luminaire"]].append(l)

    print("== Période couverte ==")
    print(f"  du {min(l['t'] for l in lignes)} au {max(l['t'] for l in lignes)} (UTC)\n")

    print("== Nombre de mesures par luminaire ==")
    for lum, ls in sorted(par_lum.items()):
        print(f"  {lum} ({ls[0]['zone']}) : {len(ls)}")
    print()

    # 1. Puissance selon l'état déclaré
    on = [l["puissance_w"] for l in lignes if l["etat"] == 1]
    off = [l["puissance_w"] for l in lignes if l["etat"] == 0]
    print("== Puissance (W) selon l'état déclaré ==")
    print(f"  etat=1 ({len(on)} mesures) : {fmt(quantiles(on))}")
    print(f"  etat=0 ({len(off)} mesures) : {fmt(quantiles(off))}")
    on_sans_ext = [p for p in on if p < 1000]
    if on_sans_ext:
        med = statistics.median(on_sans_ext)
        print(f"  médiane allumé = {med:.1f} W ; écart-type = {statistics.pstdev(on_sans_ext):.1f} W")
    # histogramme grossier pour voir les deux populations
    print("  histogramme etat=1 (tranches de 10 W, valeurs < 200 W) :")
    h = Counter(int(p // 10) * 10 for p in on if p < 200)
    for b in sorted(h):
        print(f"    {b:>4}-{b + 9:<4} W : {'#' * min(60, h[b] // 4)} {h[b]}")
    print()

    # 2. Extrêmes physiques
    print("== Extrêmes ==")
    pmax = sorted(lignes, key=lambda l: l["puissance_w"], reverse=True)[:3]
    for l in pmax:
        print(f"  puissance max : {l['puissance_w']} W ({l['luminaire']} à {l['horodatage']})")
    print(f"  puissance min : {min(l['puissance_w'] for l in lignes)} W")
    print(f"  luminosité : {fmt(quantiles([l['luminosite_lux'] for l in lignes]))}")
    print(f"  états observés : {sorted(Counter(l['etat'] for l in lignes).items())}\n")

    # 3. Écarts entre mesures consécutives d'un même luminaire
    print("== Écart entre deux mesures consécutives (minutes) ==")
    ecarts_globaux = Counter()
    for lum, ls in sorted(par_lum.items()):
        ecarts = [(b["t"] - a["t"]).total_seconds() / 60 for a, b in zip(ls, ls[1:])]
        c = Counter(ecarts)
        ecarts_globaux.update(c)
        grands = [(a["horodatage"], (b["t"] - a["t"]).total_seconds() / 60) for a, b in zip(ls, ls[1:])
                  if (b["t"] - a["t"]).total_seconds() / 60 > 5]
        print(f"  {lum} : écarts {dict(sorted(c.items()))}" + (f"  trous : {grands}" if grands else ""))
    print()

    # 4. Cohérence état / plage prévue
    print("== État déclaré vs plage prévue (18 h - 6 h UTC) ==")
    for lum, ls in sorted(par_lum.items()):
        hors = sum(1 for l in ls if l["etat"] == 1 and not prevu_allume(l["t"]))
        eteint = sum(1 for l in ls if l["etat"] == 0 and prevu_allume(l["t"]))
        print(f"  {lum} : allumé hors plage = {hors} mesures ; éteint dans la plage = {eteint}")
    print()

    # 5. Proposition de seuils
    print("== Seuils déduits ==")
    # On sépare les populations par la médiane, sans connaître les anomalies :
    # « allumé normal » = etat=1 et puissance proche de la médiane ; « quasi nul » = < 1/4 de la médiane.
    if on_sans_ext and off:
        med = statistics.median(on_sans_ext)
        normal_on = [p for p in on_sans_ext if med / 2 <= p <= med * 2]
        quasi_nul = [p for p in on + off if p < med / 4]
        q_on, q_nul = quantiles(normal_on), quantiles(quasi_nul)
        print(f"  Population « allumé » : {len(normal_on)} mesures, de {q_on[0.0]:.1f} à {q_on[1.0]:.1f} W "
              f"(médiane {med:.1f} W, écart-type {statistics.pstdev(normal_on):.1f} W)")
        print(f"  Population « quasi nulle » : {len(quasi_nul)} mesures, de {q_nul[0.0]:.1f} à {q_nul[1.0]:.1f} W")
        milieu = (q_on[0.0] + q_nul[1.0]) / 2
        print(f"  -> Panne : seuil entre les deux populations, ici ~{milieu:.0f} W ; on retient 10 W")
        print(f"     (loin du bruit d'un luminaire éteint, loin d'un luminaire allumé même dégradé).")
        print(f"     etat=1 avec puissance < 10 W : {sum(1 for p in on if p < 10)} mesures dans ce fichier.")
        print(f"  -> Valeur impossible : maximum « normal » {q_on[1.0]:.1f} W ; seuil 150 W (≈ 2,5 × nominal).")
        print(f"     mesures > 150 W : {sum(1 for l in lignes if l['puissance_w'] > 150)} ; puissance < 0 : "
              f"{sum(1 for l in lignes if l['puissance_w'] < 0)}")
    print("  Absence : le pas nominal est de 5 min ; 20 min sans mesure = 4 mesures manquées consécutives.")


if __name__ == "__main__":
    main(sys.argv[1] if len(sys.argv) > 1 else "donnees/donnees.csv")
