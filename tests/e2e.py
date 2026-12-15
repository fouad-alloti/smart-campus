#!/usr/bin/env python3
"""Recette de bout en bout de la plateforme (utilisée en local et par le pipeline CI).

Prérequis : plateforme démarrée (./scripts/demarrer.sh), fichier .env présent, python3.
Étapes :
  1. sécurité : accès anonyme refusé, mauvais mot de passe refusé, ACL appliquée ;
  2. jeu de données : génération (graine du .env), purge de la base, rejeu sans attente ;
  3. traitement : toutes les mesures reçues, décodées, stockées avec leur horodatage d'origine ;
  4. détection : chaque situation insérée par le générateur est signalée une seule fois ;
  5. visualisation : la source de données Grafana répond et CHAQUE requête du tableau de bord
     s'exécute sans erreur et renvoie des données.
Code de sortie 0 si tout passe.
"""
import base64
import json
import re
import subprocess
import sys
import time
import urllib.request
from pathlib import Path

RACINE = Path(__file__).resolve().parent.parent
ECHECS = []

# Sous Windows, la console et les sous-processus ne sont pas en UTF-8 par défaut.
if hasattr(sys.stdout, "reconfigure"):
    sys.stdout.reconfigure(encoding="utf-8", errors="replace")
UTF8 = {"encoding": "utf-8", "errors": "replace"}


def env():
    v = {}
    for l in (RACINE / ".env").read_text(encoding="utf-8").splitlines():
        if l.strip() and not l.startswith("#") and "=" in l:
            k, val = l.split("=", 1)
            v[k.strip()] = val.strip()
    return v


ENV = env()


def sh(*cmd, entree=None, ok=True):
    r = subprocess.run(cmd, cwd=RACINE, input=entree, capture_output=True, text=True, **UTF8)
    if ok and r.returncode != 0:
        raise RuntimeError(f"{' '.join(cmd)}\n{r.stdout}\n{r.stderr}")
    return r


def verifier(condition, message):
    print(("  [OK]   " if condition else "  [ÉCHEC] ") + message)
    if not condition:
        ECHECS.append(message)


def compose(*args, **kw):
    return sh("docker", "compose", *args, **kw)


def sante():
    r = compose("exec", "-T", "nodered", "node", "-e",
                "require('http').get('http://127.0.0.1:1880/sante',r=>{let d='';r.on('data',c=>d+=c);"
                "r.on('end',()=>console.log(d))})")
    return json.loads(r.stdout)


def grafana(chemin, corps=None):
    jeton = base64.b64encode(f"{ENV['GRAFANA_ADMIN_USER']}:{ENV['GRAFANA_ADMIN_PASSWORD']}".encode()).decode()
    req = urllib.request.Request(f"http://127.0.0.1:3000{chemin}",
                                 data=json.dumps(corps).encode() if corps is not None else None,
                                 headers={"Authorization": f"Basic {jeton}", "Content-Type": "application/json"})
    with urllib.request.urlopen(req, timeout=30) as r:
        return json.loads(r.read())


def flux(requete):
    """Exécute une requête Flux via la source de données Grafana (macros v.* résolues par Grafana)."""
    corps = {"from": "now-7d", "to": "now", "queries": [{
        "refId": "A", "datasource": {"type": "influxdb", "uid": "influxdb-eclairage"},
        "query": requete, "intervalMs": 300000, "maxDataPoints": 1000}]}
    res = grafana("/api/ds/query", corps)["results"]["A"]
    if res.get("error"):
        raise RuntimeError(res["error"])
    return res.get("frames", [])


def valeurs(frames):
    """Liste de dictionnaires {nom de champ: valeur} pour toutes les lignes de toutes les trames."""
    lignes = []
    for f in frames:
        champs = f["schema"]["fields"]
        cols = f["data"]["values"]
        for i in range(len(cols[0]) if cols else 0):
            ligne = {}
            for c, col in zip(champs, cols):
                ligne[c["name"]] = col[i]
                type_ = (c.get("type") or "")
                if type_ == "time":
                    ligne.setdefault("__temps", col[i])
                elif type_ == "number":
                    ligne.setdefault("__nombre", col[i])
                for k, v in (c.get("labels") or {}).items():
                    ligne[k] = v
            lignes.append(ligne)
    return lignes


def main():
    print("== 1. Sécurité du broker ==")
    r = compose("exec", "-T", "mosquitto", "mosquitto_sub", "-h", "127.0.0.1", "-t", "#", "-C", "1", "-W", "3", ok=False)
    verifier(r.returncode != 0 and "not authori" in (r.stderr + r.stdout).lower(),
             f"connexion anonyme refusée ({(r.stderr or r.stdout).strip()})")
    r = compose("exec", "-T", "mosquitto", "mosquitto_sub", "-h", "127.0.0.1", "-u", "rejeu", "-P", "mauvais",
                "-t", "#", "-C", "1", "-W", "3", ok=False)
    verifier(r.returncode != 0, "mauvais mot de passe refusé")
    # ACL : le compte « rejeu » ne peut pas publier de fausse alerte
    ecoute = subprocess.Popen(["docker", "compose", "exec", "-T", "mosquitto", "sh", "-c",
                               'mosquitto_sub -h 127.0.0.1 -u superviseur -P "$MQTT_SUPERVISEUR_PASSWORD" '
                               '-t campus/alertes/test -C 1 -W 6'],
                              cwd=RACINE, stdout=subprocess.PIPE, stderr=subprocess.PIPE, text=True, **UTF8)
    time.sleep(2)
    compose("exec", "-T", "mosquitto", "sh", "-c",
            'mosquitto_pub -h 127.0.0.1 -u rejeu -P "$MQTT_REJEU_PASSWORD" -t campus/alertes/test -m intrus -q 1')
    sortie, _ = ecoute.communicate(timeout=15)
    verifier("intrus" not in sortie, "ACL : publication de « rejeu » sur campus/alertes/# bloquée")

    print("== 1 bis. Aucun secret dans le dépôt ==")
    suivis = sh("git", "ls-files", ok=False).stdout.split()
    verifier(".env" not in suivis, ".env non versionné")
    secrets = [v for k, v in ENV.items() if re.search(r"PASSWORD|TOKEN", k) and len(v) >= 16]
    fuite = [f for f in suivis if (RACINE / f).is_file()
             and any(s in (RACINE / f).read_text(encoding="utf-8", errors="ignore") for s in secrets)]
    verifier(not fuite, f"aucun secret du .env dans les fichiers suivis {fuite or ''}")

    print("== 2. Génération et rejeu ==")
    graine = ENV.get("GRAINE", "7392")
    gen = compose("run", "--rm", "--no-deps", "rejeu", "python", "generer_donnees.py", "--cas", "eclairage",
                  "--graine", graine, "--sortie", "/donnees/donnees.csv", "--solution").stdout
    print("  " + gen.replace("\n", "\n  ").rstrip())
    n_lignes = int(re.search(r"(\d+) mesures", gen).group(1))
    attendu = {
        "hors_plage": re.search(r"Allumé hors plage \((lum-[^)]+)\)", gen).group(1),
        "panne": re.search(r"Panne présumée \((lum-[^)]+)\)", gen).group(1),
        "absence": re.search(r"Luminaire muet \((lum-[^)]+)\)", gen).group(1),
        "valeur_impossible": re.search(r"Valeur aberrante \((lum-[^)]+)\)", gen).group(1),
    }
    compose("exec", "-T", "influxdb", "sh", "-c",
            'influx delete --org "$DOCKER_INFLUXDB_INIT_ORG" --token "$DOCKER_INFLUXDB_INIT_ADMIN_TOKEN" '
            '--bucket eclairage --start 1970-01-01T00:00:00Z --stop 2100-01-01T00:00:00Z')
    compose("exec", "-T", "nodered", "node", "-e",
            "require('http').request({host:'127.0.0.1',port:1880,path:'/reinitialiser',method:'POST'},"
            "r=>process.exit(r.statusCode===200?0:1)).end()")
    compose("run", "--rm", "rejeu", "python", "rejeu.py", "--fichier", "/donnees/donnees.csv",
            "--hote", "mosquitto", "--vitesse", "0")

    print("== 3. Traitement et stockage ==")
    fin = time.time() + 90
    while time.time() < fin and sante()["compteurs"]["mesures"] < n_lignes:
        time.sleep(2)
    s = sante()
    verifier(s["compteurs"]["mesures"] == n_lignes, f"{s['compteurs']['mesures']}/{n_lignes} mesures traitées par Node-RED")
    time.sleep(3)  # dernier lot d'écriture (1 s)
    stockees = valeurs(flux('from(bucket: "eclairage") |> range(start: -7d) '
                            '|> filter(fn: (r) => r._measurement == "eclairage" and r._field == "etat") '
                            '|> group() |> count()'))
    nb = stockees[0]["__nombre"] if stockees else 0
    verifier(nb == n_lignes - 1, f"{nb} mesures stockées (attendu {n_lignes - 1} : {n_lignes} reçues - 1 valeur impossible écartée)")
    premiere = valeurs(flux('from(bucket: "eclairage") |> range(start: -7d) '
                            '|> filter(fn: (r) => r._measurement == "eclairage" and r._field == "etat") '
                            '|> group() |> first()'))
    csv1 = (RACINE / "donnees" / "donnees.csv").read_text(encoding="utf-8").splitlines()[1].split(",")[0]
    t_influx = time.strftime("%Y-%m-%dT%H:%M:%SZ", time.gmtime(premiere[0]["__temps"] / 1000)) if premiere else None
    verifier(t_influx == csv1, f"horodatage d'origine conservé (CSV {csv1} = InfluxDB {t_influx})")

    print("== 4. Détection ==")
    alertes = valeurs(flux('from(bucket: "eclairage") |> range(start: -7d) '
                           '|> filter(fn: (r) => r._measurement == "alertes" and r._field == "nombre" and r.phase == "debut") '
                           '|> group() |> keep(columns: ["_time", "type", "luminaire"])'))
    obtenu = {}
    for a in alertes:
        obtenu.setdefault(a["type"], []).append(a["luminaire"])
    for type_, lum in attendu.items():
        verifier(obtenu.get(type_) == [lum], f"{type_} : attendu [{lum}], détecté {obtenu.get(type_, [])}")
    verifier(len(alertes) == 4, f"{len(alertes)} alertes au total (une par situation, aucun faux positif)")

    print("== 5. Visualisation ==")
    h = grafana("/api/datasources/uid/influxdb-eclairage/health")
    verifier(h.get("status") == "OK", f"source de données Grafana : {h.get('message')}")
    tableau = grafana("/api/dashboards/uid/smart-campus-eclairage")["dashboard"]
    for p in tableau["panels"]:
        for t in p.get("targets", []):
            try:
                frames = flux(t["query"])
                verifier(any(valeurs([f]) for f in frames), f"panneau « {p['title']} » : données présentes")
            except Exception as e:  # noqa: BLE001
                verifier(False, f"panneau « {p['title']} » : {e}")
    for a in tableau["annotations"]["list"]:
        if "target" in a:
            try:
                verifier(bool(valeurs(flux(a["target"]["query"]))), f"annotations « {a['name']} »")
            except Exception as e:  # noqa: BLE001
                verifier(False, f"annotations « {a['name']} » : {e}")

    print()
    if ECHECS:
        print(f"{len(ECHECS)} vérification(s) en échec")
        sys.exit(1)
    print("Recette de bout en bout réussie.")


if __name__ == "__main__":
    main()
