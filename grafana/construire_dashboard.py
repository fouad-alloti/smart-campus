#!/usr/bin/env python3
"""Génère grafana/dashboards/eclairage.json (tableau de bord versionné et provisionné).

Après modification : python grafana/construire_dashboard.py
(le CI vérifie que le fichier JSON est à jour).
"""
import json
from pathlib import Path

DS = {"type": "influxdb", "uid": "influxdb-eclairage"}
B = 'from(bucket: "eclairage")\n  |> range(start: v.timeRangeStart, stop: v.timeRangeStop)\n'

LIBELLES = (
    'if r.type == "absence" then "Luminaire muet" '
    'else if r.type == "panne" then "Panne présumée" '
    'else if r.type == "hors_plage" then "Allumé hors plage" '
    'else if r.type == "valeur_impossible" then "Valeur impossible" else r.type'
)

ETAT_MAPPING = [{"type": "value", "options": {
    "0": {"text": "Éteint", "color": "#5a6170", "index": 0},
    "1": {"text": "Allumé", "color": "#f2cc0c", "index": 1}}}]

_id = 0


def panneau(type_, titre, x, y, w, h, requetes, description="", **kw):
    global _id
    _id += 1
    p = {
        "id": _id, "type": type_, "title": titre, "description": description,
        "datasource": DS, "gridPos": {"x": x, "y": y, "w": w, "h": h},
        "targets": [{"refId": chr(65 + i), "datasource": DS, "query": q} for i, q in enumerate(requetes)],
    }
    p.update(kw)
    return p


def stat(titre, x, y, w, requete, description, unite="short", nom="", couleur="blue", seuils=None):
    return panneau("stat", titre, x, y, w, 4, [requete], description,
                   fieldConfig={"defaults": {
                       "unit": unite, "noValue": "0", "displayName": nom, "decimals": 0 if unite == "short" else 2,
                       "color": {"mode": "fixed" if not seuils else "thresholds", "fixedColor": couleur},
                       "thresholds": {"mode": "absolute", "steps": seuils or [{"color": couleur, "value": None}]},
                   }, "overrides": []},
                   options={"reduceOptions": {"calcs": ["lastNotNull"], "fields": "", "values": False},
                            "colorMode": "background", "graphMode": "none", "textMode": "value_and_name",
                            "justifyMode": "center", "orientation": "auto", "wideLayout": True,
                            "showPercentChange": False})


def serie(titre, x, y, w, h, requete, description, unite, nom, **custom):
    return panneau("timeseries", titre, x, y, w, h, [requete], description,
                   fieldConfig={"defaults": {
                       "unit": unite, "displayName": nom, "color": {"mode": "palette-classic"},
                       "custom": {"drawStyle": "line", "lineWidth": 1, "fillOpacity": 8, "showPoints": "never",
                                  "spanNulls": False, "insertNulls": 600000, "lineInterpolation": "linear",
                                  "axisPlacement": "auto", **custom},
                   }, "overrides": []},
                   options={"legend": {"displayMode": "list", "placement": "bottom", "showLegend": True},
                            "tooltip": {"mode": "multi", "sort": "none"}})


panels = [
    # ---- Ligne 1 : synthèse ----
    stat("Situations anormales", 0, 0, 4,
         B + '  |> filter(fn: (r) => r._measurement == "alertes" and r._field == "nombre" and r.phase == "debut")\n'
             '  |> group()\n  |> count()',
         "Nombre de situations détectées (une alerte par situation, pas par mesure).",
         nom="Total", seuils=[{"color": "green", "value": None}, {"color": "red", "value": 1}]),
    stat("Alertes par type", 4, 0, 10,
         B + '  |> filter(fn: (r) => r._measurement == "alertes" and r._field == "nombre" and r.phase == "debut")\n'
             '  |> group()\n'
             f'  |> map(fn: (r) => ({{r with type: {LIBELLES}}}))\n'
             '  |> group(columns: ["type"])\n  |> count()',
         "Répartition des situations détectées par type.", nom="${__field.labels.type}", couleur="dark-red"),
    stat("Messages rejetés", 14, 0, 4,
         B + '  |> filter(fn: (r) => r._measurement == "rejets" and r._field == "sujet")\n'
             '  |> group()\n  |> count()',
         "Messages invalides (format, sujet incohérent) ou valeurs impossibles écartés des graphiques.",
         nom="Rejets", couleur="orange"),
    stat("Énergie consommée par zone", 18, 0, 6,
         B + '  |> filter(fn: (r) => r._measurement == "eclairage" and r._field == "puissance_w")\n'
             '  |> integral(unit: 1h)\n  |> group(columns: ["zone"])\n  |> sum()\n'
             '  |> map(fn: (r) => ({r with _value: r._value / 1000.0}))',
         "Intégrale de la puissance sur la période affichée (kWh).", unite="kwatth",
         nom="${__field.labels.zone}", couleur="purple"),

    # ---- Ligne 2 : état ----
    panneau("state-timeline", "État des luminaires (plage prévue : 18 h – 6 h UTC)", 0, 4, 24, 7,
            [B + '  |> filter(fn: (r) => r._measurement == "eclairage" and r._field == "etat")\n'
                 '  |> keep(columns: ["_time", "_value", "luminaire"])'],
            "État déclaré par chaque luminaire. Les trous correspondent à une absence de mesures (luminaire muet).",
            fieldConfig={"defaults": {
                "displayName": "${__field.labels.luminaire}", "mappings": ETAT_MAPPING,
                "color": {"mode": "thresholds"},
                "thresholds": {"mode": "absolute", "steps": [{"color": "#5a6170", "value": None},
                                                            {"color": "#f2cc0c", "value": 1}]},
                "custom": {"fillOpacity": 80, "lineWidth": 0, "insertNulls": 600000, "spanNulls": False},
            }, "overrides": []},
            options={"mergeValues": True, "showValue": "never", "alignValue": "left", "rowHeight": 0.85,
                     "legend": {"displayMode": "list", "placement": "bottom", "showLegend": True},
                     "tooltip": {"mode": "single", "sort": "none"}}),

    # ---- Ligne 3 : puissances ----
    serie("Puissance par luminaire", 0, 11, 12, 8,
          B + '  |> filter(fn: (r) => r._measurement == "eclairage" and r._field == "puissance_w")\n'
              '  |> aggregateWindow(every: v.windowPeriod, fn: mean, createEmpty: false)\n'
              '  |> keep(columns: ["_time", "_value", "luminaire"])',
          "Puissance instantanée (W). Une panne présumée apparaît comme un luminaire allumé à ~0 W.",
          "watt", "${__field.labels.luminaire}"),
    serie("Consommation par zone", 12, 11, 12, 8,
          B + '  |> filter(fn: (r) => r._measurement == "eclairage" and r._field == "puissance_w")\n'
              '  |> group(columns: ["zone"])\n  |> sort(columns: ["_time"])\n'
              '  |> aggregateWindow(every: 5m, fn: sum, createEmpty: false)\n'
              '  |> keep(columns: ["_time", "_value", "zone"])',
          "Somme des puissances des luminaires de chaque zone (pas de 5 min).",
          "watt", "Zone ${__field.labels.zone}", drawStyle="line", fillOpacity=20),

    # ---- Ligne 4 : luminosité + dernières valeurs ----
    serie("Luminosité mesurée", 0, 19, 12, 8,
          B + '  |> filter(fn: (r) => r._measurement == "eclairage" and r._field == "luminosite_lux")\n'
              '  |> aggregateWindow(every: v.windowPeriod, fn: mean, createEmpty: false)\n'
              '  |> keep(columns: ["_time", "_value", "luminaire"])',
          "Luminosité au niveau de chaque luminaire (lux).", "lux", "${__field.labels.luminaire}"),
    panneau("table", "Dernière valeur par luminaire", 12, 19, 12, 8,
            [B + '  |> filter(fn: (r) => r._measurement == "eclairage")\n'
                 '  |> last()\n'
                 '  |> pivot(rowKey: ["_time"], columnKey: ["_field"], valueColumn: "_value")\n'
                 '  |> group()\n'
                 '  |> keep(columns: ["luminaire", "zone", "_time", "etat", "puissance_w", "luminosite_lux"])\n'
                 '  |> sort(columns: ["luminaire"])'],
            "Dernière mesure reçue pour chaque luminaire (une date ancienne signale un luminaire muet).",
            fieldConfig={"defaults": {"custom": {"align": "auto", "cellOptions": {"type": "auto"}}},
                          "overrides": [
                              {"matcher": {"id": "byName", "options": "etat"},
                               "properties": [{"id": "mappings", "value": ETAT_MAPPING},
                                              {"id": "custom.cellOptions", "value": {"type": "color-text"}}]},
                              {"matcher": {"id": "byName", "options": "puissance_w"},
                               "properties": [{"id": "unit", "value": "watt"}]},
                              {"matcher": {"id": "byName", "options": "luminosite_lux"},
                               "properties": [{"id": "unit", "value": "lux"}]}]},
            transformations=[{"id": "organize", "options": {
                "indexByName": {"luminaire": 0, "zone": 1, "_time": 2, "etat": 3, "puissance_w": 4, "luminosite_lux": 5},
                "renameByName": {"luminaire": "Luminaire", "zone": "Zone", "_time": "Dernière mesure (UTC)",
                                 "etat": "État", "puissance_w": "Puissance", "luminosite_lux": "Luminosité"}}}],
            options={"showHeader": True, "cellHeight": "sm", "footer": {"show": False}}),

    # ---- Ligne 5 : journal des alertes ----
    panneau("table", "Journal des alertes", 0, 27, 24, 10,
            ['import "influxdata/influxdb/schema"\n\n' + B
             + '  |> filter(fn: (r) => r._measurement == "alertes")\n'
               '  |> schema.fieldsAsCols()\n  |> group()\n'
               f'  |> map(fn: (r) => ({{r with type: {LIBELLES}}}))\n'
               '  |> keep(columns: ["_time", "phase", "type", "luminaire", "zone", "message", "duree_min", "detecte_a"])\n'
               '  |> sort(columns: ["_time"], desc: true)'],
            "Début et fin de chaque situation, datés avec l'horloge des mesures (pas celle de la machine).",
            fieldConfig={"defaults": {"custom": {"align": "auto", "cellOptions": {"type": "auto"}}},
                          "overrides": [
                              {"matcher": {"id": "byName", "options": "phase"},
                               "properties": [{"id": "mappings", "value": [{"type": "value", "options": {
                                   "debut": {"text": "DÉBUT", "color": "red", "index": 0},
                                   "fin": {"text": "fin", "color": "green", "index": 1}}}]},
                                   {"id": "custom.cellOptions", "value": {"type": "color-text"}},
                                   {"id": "custom.width", "value": 80}]},
                              {"matcher": {"id": "byName", "options": "message"},
                               "properties": [{"id": "custom.width", "value": 520}]},
                              {"matcher": {"id": "byName", "options": "duree_min"},
                               "properties": [{"id": "unit", "value": "m"}]}]},
            transformations=[{"id": "organize", "options": {
                "indexByName": {"_time": 0, "phase": 1, "type": 2, "luminaire": 3, "zone": 4,
                                "message": 5, "duree_min": 6, "detecte_a": 7},
                "renameByName": {"_time": "Horodatage (UTC)", "phase": "Phase", "type": "Situation",
                                 "luminaire": "Luminaire", "zone": "Zone", "message": "Détail",
                                 "duree_min": "Durée", "detecte_a": "Détectée à (horloge des mesures)"}}}],
            options={"showHeader": True, "cellHeight": "sm", "footer": {"show": False},
                     "sortBy": [{"displayName": "Horodatage (UTC)", "desc": True}]}),
]

dashboard = {
    "uid": "smart-campus-eclairage",
    "title": "Smart Campus — Éclairage extérieur",
    "description": "Supervision des luminaires : état, consommation, luminosité et alertes.",
    "tags": ["smart-campus", "iot", "eclairage"],
    "timezone": "utc",
    "editable": False,
    "graphTooltip": 1,
    "refresh": "5s",
    "time": {"from": "now-25h", "to": "now"},
    "timepicker": {"refresh_intervals": ["5s", "10s", "30s", "1m", "5m"]},
    "schemaVersion": 39,
    "version": 1,
    "fiscalYearStartMonth": 0,
    "liveNow": False,
    "links": [],
    "templating": {"list": []},
    "annotations": {"list": [
        {"builtIn": 1, "datasource": {"type": "grafana", "uid": "-- Grafana --"}, "enable": True,
         "hide": True, "iconColor": "rgba(0, 211, 255, 1)", "name": "Annotations & Alerts", "type": "dashboard"},
        {"datasource": DS, "enable": True, "hide": False, "iconColor": "red", "name": "Début d'alerte",
         "target": {"refId": "Anno", "query": B
                    + '  |> filter(fn: (r) => r._measurement == "alertes" and r.phase == "debut" and r._field == "message")\n'
                      '  |> group()\n'
                      '  |> map(fn: (r) => ({_time: r._time, text: r.type + " · " + r.luminaire + " — " + r._value}))'},
         "mappings": {"time": {"source": "field", "value": "_time"}, "text": {"source": "field", "value": "text"}}},
    ]},
    "panels": panels,
}

if __name__ == "__main__":
    sortie = Path(__file__).parent / "dashboards" / "eclairage.json"
    sortie.write_text(json.dumps(dashboard, indent=2, ensure_ascii=False) + "\n", encoding="utf-8")
    print(f"{sortie} régénéré ({len(panels)} panneaux)")
