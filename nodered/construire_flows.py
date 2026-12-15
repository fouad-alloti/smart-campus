#!/usr/bin/env python3
"""Génère nodered/flows.json (le flux Node-RED versionné) à partir de ce script lisible.

Le code JavaScript des nœuds « function » est écrit ici en clair ; la logique métier
elle-même est dans nodered/lib/detection.js (testée par node --test).
Après modification : python nodered/construire_flows.py   (le CI vérifie que flows.json est à jour)
"""
import json
from pathlib import Path

ICI = Path(__file__).parent

TRAITEMENT = r"""
// Décodage, validation, détection — logique dans /config/lib/detection.js
const det = global.get('detection');
const cfg = global.get('config');
const etat = flow.get('etat', 'fichier') || det.creerEtat();
const recu = Date.now();

const v = det.valider(msg.topic, msg.payload);
if (!v.ok) {
    etat.compteurs.rejets += 1;
    flow.set('etat', etat, 'fichier');
    node.warn(`message rejeté (${v.raison}) sur ${msg.topic}`);
    // pas d'horodatage de mesure fiable : on date le rejet à la réception
    return [[{ payload: det.ligneRejet(v.raison, msg.topic, msg.payload, recu) }], null];
}

const r = det.traiter(etat, v.mesure, cfg);
if (r.reinitialise) node.warn('nouveau rejeu détecté (recul du temps) : état de détection réinitialisé');
if (!r.stocker) etat.compteurs.rejets += 1;
flow.set('etat', etat, 'fichier');

const lignes = [r.stocker
    ? det.ligneMesure(v.mesure)
    : det.ligneRejet('valeur_impossible', msg.topic, msg.payload, v.mesure.t)];
const alertes = [];
for (const e of r.evenements) {
    lignes.push(det.ligneAlerte(e));
    alertes.push({ topic: `campus/alertes/${e.type}/${e.luminaire}`, payload: e });
    node.warn(`ALERTE ${e.phase.toUpperCase()} [${e.type}] ${e.luminaire} (${e.zone}) @ ${e.horodatage} : ${e.message}`);
}
node.status({ fill: alertes.length ? 'red' : 'green', shape: 'dot',
    text: `${etat.compteurs.mesures} mesures · ${etat.compteurs.alertes} alertes · ${etat.compteurs.rejets} rejets` });
return [lignes.map((l) => ({ payload: l })), alertes];
""".strip()

REQUETE_INFLUX = r"""
// Écriture par lot via l'API HTTP v2 d'InfluxDB (line protocol, précision ms).
const org = encodeURIComponent(env.get('INFLUX_ORG'));
const bucket = encodeURIComponent(env.get('INFLUX_BUCKET'));
msg.lignes = msg.payload.split('\n').length;
msg.method = 'POST';
msg.url = `${env.get('INFLUX_URL')}/api/v2/write?org=${org}&bucket=${bucket}&precision=ms`;
msg.headers = {
    Authorization: `Token ${env.get('INFLUX_TOKEN')}`,
    'Content-Type': 'text/plain; charset=utf-8',
};
return msg;
""".strip()

CONTROLE = r"""
// InfluxDB répond 204 quand le lot est accepté.
const total = (context.get('lignes') || 0) + (msg.statusCode === 204 ? msg.lignes : 0);
context.set('lignes', total);
if (msg.statusCode !== 204) {
    node.status({ fill: 'red', shape: 'ring', text: `erreur ${msg.statusCode}` });
    node.error(`écriture InfluxDB refusée (${msg.statusCode}) : ${msg.payload}`, msg);
    return null;
}
node.status({ fill: 'green', shape: 'dot', text: `${total} lignes écrites` });
return null;
""".strip()

SANTE = r"""
const etat = flow.get('etat', 'fichier');
msg.payload = {
    statut: 'ok',
    filigrane: etat && etat.filigrane ? new Date(etat.filigrane).toISOString() : null,
    compteurs: etat ? etat.compteurs : { mesures: 0, rejets: 0, alertes: 0 },
    situations_actives: etat ? Object.entries(etat.luminaires).flatMap(([id, l]) =>
        Object.entries(l.situations).filter(([, s]) => s.actif).map(([type]) => `${type}:${id}`)) : [],
};
msg.headers = { 'Content-Type': 'application/json' };
return msg;
""".strip()

REINIT = r"""
const det = global.get('detection');
flow.set('etat', det.creerEtat(), 'fichier');
node.warn('état de détection réinitialisé (demande manuelle)');
msg.payload = { statut: 'réinitialisé' };
return msg;
""".strip()

TAB = "onglet-eclairage"


def noeud(id_, type_, x, y, wires=None, **kw):
    n = {"id": id_, "type": type_, "z": TAB, "x": x, "y": y, **kw}
    if wires is not None:
        n["wires"] = wires
    return n


flows = [
    {"id": TAB, "type": "tab", "label": "Smart Campus — éclairage", "disabled": False,
     "info": "Acquisition MQTT → validation → détection → InfluxDB ; alertes publiées sur campus/alertes/#"},
    {
        "id": "broker-mosquitto", "type": "mqtt-broker", "name": "Mosquitto",
        "broker": "${MQTT_HOST}", "port": "${MQTT_PORT}", "clientid": "nodered-plateforme",
        "autoConnect": True, "usetls": False, "protocolVersion": "4", "keepalive": "30",
        "cleansession": False, "autoUnsubscribe": False,
        "birthTopic": "", "birthQos": "0", "birthPayload": "", "birthMsg": {},
        "closeTopic": "", "closeQos": "0", "closePayload": "", "closeMsg": {},
        "willTopic": "", "willQos": "0", "willPayload": "", "willMsg": {},
        "userProps": "", "sessionExpiry": "",
    },
    {"id": "commentaire", "type": "comment", "z": TAB, "name": "Configuration versionnée — ne pas modifier dans l'éditeur (voir nodered/construire_flows.py)", "info": "", "x": 380, "y": 40, "wires": []},

    # 1. Acquisition
    noeud("mqtt-mesures", "mqtt in", 150, 120, [["traitement"]],
          name="Mesures luminaires", topic="campus/+/eclairage/+", qos="1", datatype="utf8",
          broker="broker-mosquitto", nl=False, rap=True, rh=0, inputs=0),

    # 2. Traitement + 5. Surveillance
    noeud("traitement", "function", 420, 120, [["lot-influx"], ["mqtt-alertes", "journal-alertes"]],
          name="Décodage · validation · détection", func=TRAITEMENT, outputs=2, timeout=0,
          noerr=0, initialize="", finalize="", libs=[]),

    # 3. Stockage (par lots)
    noeud("lot-influx", "join", 690, 100, [["requete-influx"]],
          name="Lot (200 lignes ou 1 s)", mode="custom", build="string", property="payload",
          propertyType="msg", key="topic", joiner="\\n", joinerType="str", useparts=False,
          accumulate=False, timeout="1", count="200", reduceRight=False, reduceExp="",
          reduceInit="", reduceInitType="", reduceFixup=""),
    noeud("requete-influx", "function", 900, 100, [["http-influx"]],
          name="Requête InfluxDB", func=REQUETE_INFLUX, outputs=1, timeout=0, noerr=0,
          initialize="", finalize="", libs=[]),
    noeud("http-influx", "http request", 1100, 100, [["controle-ecriture"]],
          name="POST /api/v2/write", method="use", ret="txt", paytoqs="ignore", url="",
          tls="", persist=True, proxy="", insecureHTTPParser=False, authType="",
          senderr=False, headers=[]),
    noeud("controle-ecriture", "function", 1300, 100, [],
          name="Contrôle écriture", func=CONTROLE, outputs=0, timeout=0, noerr=0,
          initialize="", finalize="", libs=[]),

    # Alertes : MQTT + journal
    noeud("mqtt-alertes", "mqtt out", 700, 160, None,
          name="campus/alertes/<type>/<luminaire>", topic="", qos="1", retain="false",
          respTopic="", contentType="", userProps="", correl="", expiry="", broker="broker-mosquitto"),
    noeud("journal-alertes", "debug", 690, 200, [],
          name="Journal des alertes", active=True, tosidebar=True, console=False,
          tostatus=False, complete="payload", targetType="msg", statusVal="", statusType="auto"),

    # Santé
    noeud("http-sante", "http in", 140, 280, [["sante"]],
          name="GET /sante", url="/sante", method="get", upload=False, swaggerDoc=""),
    noeud("sante", "function", 340, 280, [["reponse-sante"]],
          name="État de la plateforme", func=SANTE, outputs=1, timeout=0, noerr=0,
          initialize="", finalize="", libs=[]),
    noeud("reponse-sante", "http response", 530, 280, [],
          name="", statusCode="200", headers={}),

    # Réinitialisation manuelle (avant un nouveau rejeu)
    noeud("http-reinit", "http in", 150, 340, [["reinit"]],
          name="POST /reinitialiser", url="/reinitialiser", method="post", upload=False, swaggerDoc=""),
    noeud("reinit", "function", 360, 340, [["reponse-reinit"]],
          name="Réinitialiser la détection", func=REINIT, outputs=1, timeout=0, noerr=0,
          initialize="", finalize="", libs=[]),
    noeud("reponse-reinit", "http response", 560, 340, [],
          name="", statusCode="200", headers={}),

    # Erreurs
    noeud("capture-erreurs", "catch", 130, 420, [["journal-erreurs"]],
          name="Toutes les erreurs", scope=None, uncaught=False),
    noeud("journal-erreurs", "debug", 360, 420, [],
          name="Erreurs (console)", active=True, tosidebar=True, console=True,
          tostatus=False, complete="error", targetType="msg", statusVal="", statusType="auto"),
]

# Identifiants : uniquement des références à des variables d'environnement.
CREDENTIALS = {"broker-mosquitto": {"user": "${MQTT_NODERED_USER}", "password": "${MQTT_NODERED_PASSWORD}"}}

if __name__ == "__main__":
    (ICI / "flows.json").write_text(json.dumps(flows, indent=4, ensure_ascii=False) + "\n", encoding="utf-8")
    (ICI / "flows_cred.json").write_text(json.dumps(CREDENTIALS, indent=4) + "\n", encoding="utf-8")
    print("nodered/flows.json et nodered/flows_cred.json régénérés")
