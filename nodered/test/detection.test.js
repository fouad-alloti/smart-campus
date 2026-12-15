'use strict';
// Tests unitaires de la logique de traitement : node --test nodered/test/
const test = require('node:test');
const assert = require('node:assert/strict');
const { execFileSync } = require('node:child_process');
const fs = require('node:fs');
const os = require('node:os');
const path = require('node:path');
const det = require('../lib/detection.js');

const cfg = det.CONFIG_DEFAUT;
const T0 = Date.parse('2026-12-15T20:00:00Z'); // 20 h UTC : plage d'allumage

function msg(id, tMs, { etat = 1, p = 55, lux = 150 } = {}) {
  const zone = id.includes('z1') ? 'Z1' : 'Z2';
  return {
    sujet: `campus/${zone.toLowerCase()}/eclairage/${id}`,
    charge: JSON.stringify({ horodatage: new Date(tMs).toISOString().replace('.000Z', 'Z'), luminaire: id, zone, etat, puissance_w: p, luminosite_lux: lux }),
  };
}

function rejouer(etat, messages) {
  const evts = [];
  for (const { sujet, charge } of messages) {
    const v = det.valider(sujet, charge);
    assert.ok(v.ok, v.raison);
    evts.push(...det.traiter(etat, v.mesure, cfg).evenements);
  }
  return evts;
}

/** 4 luminaires, `n` pas de 5 min, avec une fonction de modification par (id, i). */
function scenario(n, debut, modif = () => ({})) {
  const ids = Object.keys(cfg.luminaires);
  const out = [];
  for (let i = 0; i < n; i++) {
    for (const id of ids) {
      const o = modif(id, i);
      if (o === null) continue; // luminaire muet
      out.push(msg(id, debut + i * 5 * 60000, o));
    }
  }
  return out;
}

test('validation : message conforme', () => {
  const { sujet, charge } = msg('lum-z1-01', T0);
  const v = det.valider(sujet, charge);
  assert.equal(v.ok, true);
  assert.equal(v.mesure.t, T0);
  assert.equal(v.mesure.zone, 'Z1');
});

test('validation : rejets', () => {
  const ok = JSON.parse(msg('lum-z1-01', T0).charge);
  const cas = [
    ['campus/z1/energie/lum-z1-01', ok, 'sujet_invalide'],
    ['campus/z1/eclairage/lum-z1-01', '{pas du json', 'json_invalide'],
    ['campus/z1/eclairage/lum-z1-01', { ...ok, horodatage: '15/12/2026' }, 'horodatage_invalide'],
    ['campus/z1/eclairage/lum-z1-01', { ...ok, luminaire: 'lum-z1-02' }, 'luminaire_incoherent'],
    ['campus/z2/eclairage/lum-z1-01', ok, 'zone_incoherente'],
    ['campus/z1/eclairage/lum-z1-01', { ...ok, etat: '1' }, 'etat_invalide'],
    ['campus/z1/eclairage/lum-z1-01', { ...ok, puissance_w: 'NaN' }, 'puissance_invalide'],
    ['campus/z1/eclairage/lum-z1-01', (({ luminosite_lux, ...r }) => r)(ok), 'champ_manquant_luminosite_lux'],
  ];
  for (const [sujet, charge, raison] of cas) {
    const v = det.valider(sujet, typeof charge === 'string' ? charge : JSON.stringify(charge));
    assert.equal(v.ok, false);
    assert.equal(v.raison, raison);
  }
});

test('plage prévue 18 h - 6 h UTC', () => {
  assert.equal(det.prevuAllume(Date.parse('2026-12-15T18:00:00Z'), cfg), true);
  assert.equal(det.prevuAllume(Date.parse('2026-12-15T05:59:00Z'), cfg), true);
  assert.equal(det.prevuAllume(Date.parse('2026-12-15T06:00:00Z'), cfg), false);
  assert.equal(det.prevuAllume(Date.parse('2026-12-15T17:59:00Z'), cfg), false);
});

test('fonctionnement normal : aucune alerte', () => {
  const evts = rejouer(det.creerEtat(), scenario(50, T0));
  assert.deepEqual(evts, []);
});

test('absence : une seule alerte, détectée sur l\'horloge des mesures, puis fin', () => {
  // lum-z2-02 muet de i=10 à i=30 (100 min)
  const evts = rejouer(det.creerEtat(), scenario(50, T0, (id, i) => (id === 'lum-z2-02' && i >= 10 && i < 30 ? null : {})));
  const debut = evts.filter((e) => e.type === 'absence' && e.phase === 'debut');
  const fin = evts.filter((e) => e.type === 'absence' && e.phase === 'fin');
  assert.equal(debut.length, 1);
  assert.equal(debut[0].luminaire, 'lum-z2-02');
  assert.equal(debut[0].t, T0 + 9 * 5 * 60000); // dernière mesure reçue
  assert.equal(fin.length, 1);
  assert.equal(fin[0].duree_min, 105);
  assert.equal(evts.length, 2);
});

test('absence courte (< seuil) : pas d\'alerte', () => {
  const evts = rejouer(det.creerEtat(), scenario(50, T0, (id, i) => (id === 'lum-z1-01' && i >= 10 && i < 13 ? null : {})));
  assert.deepEqual(evts, []);
});

test('luminaire jamais vu : détecté grâce à l\'inventaire', () => {
  const evts = rejouer(det.creerEtat(), scenario(10, T0, (id) => (id === 'lum-z1-02' ? null : {})));
  assert.equal(evts.length, 1);
  assert.equal(evts[0].luminaire, 'lum-z1-02');
  assert.equal(evts[0].type, 'absence');
});

test('hors plage : début après confirmation, une seule alerte, fin', () => {
  const jour = Date.parse('2026-12-15T09:00:00Z');
  const evts = rejouer(det.creerEtat(), scenario(40, jour, (id, i) => (
    id === 'lum-z2-01' && i >= 5 && i < 23 ? { etat: 1, p: 55, lux: 15000 } : { etat: 0, p: 0.2, lux: 15000 })));
  const d = evts.filter((e) => e.phase === 'debut');
  assert.equal(d.length, 1);
  assert.equal(d[0].type, 'hors_plage');
  assert.equal(d[0].t, jour + 5 * 5 * 60000);
  const f = evts.filter((e) => e.phase === 'fin');
  assert.equal(f.length, 1);
  assert.equal(f[0].duree_min, 90);
});

test('hors plage isolé (1 mesure) : filtré par la confirmation', () => {
  const jour = Date.parse('2026-12-15T09:00:00Z');
  const evts = rejouer(det.creerEtat(), scenario(20, jour, (id, i) => (
    id === 'lum-z2-01' && i === 5 ? { etat: 1 } : { etat: 0, p: 0.1 })));
  assert.deepEqual(evts, []);
});

test('panne présumée : allumé à ~0 W', () => {
  const evts = rejouer(det.creerEtat(), scenario(40, T0, (id, i) => (id === 'lum-z1-02' && i >= 10 && i < 22 ? { etat: 1, p: 0.3 } : {})));
  const d = evts.filter((e) => e.phase === 'debut');
  assert.equal(d.length, 1);
  assert.equal(d[0].type, 'panne');
  assert.equal(evts.filter((e) => e.phase === 'fin').length, 1);
});

test('valeur impossible : alerte ponctuelle, mesure non stockée', () => {
  const etat = det.creerEtat();
  rejouer(etat, scenario(5, T0));
  const v = det.valider(...Object.values(msg('lum-z1-01', T0 + 5 * 5 * 60000, { p: 9999 })));
  const r = det.traiter(etat, v.mesure, cfg);
  assert.equal(r.stocker, false);
  assert.equal(r.evenements.length, 1);
  assert.equal(r.evenements[0].type, 'valeur_impossible');
  for (const p of [-500, 150.1]) {
    const v2 = det.valider(...Object.values(msg('lum-z1-02', T0 + 6 * 5 * 60000 + p, { p })));
    assert.equal(det.traiter(etat, v2.mesure, cfg).evenements[0].type, 'valeur_impossible');
  }
});

test('doublon ignoré par la détection, nouveau rejeu réinitialise l\'état', () => {
  const etat = det.creerEtat();
  const msgs = scenario(10, T0);
  rejouer(etat, msgs);
  const v = det.valider(msgs[0].sujet, msgs[0].charge);
  const r = det.traiter(etat, v.mesure, cfg);
  assert.equal(r.doublon, true);
  // même fichier rejoué 24 h plus tôt => réinitialisation, pas de fausse alerte
  const r2 = rejouer(etat, scenario(10, T0 - 24 * 3600000));
  assert.deepEqual(r2, []);
});

test('flux interrompu pour tous puis repris (nouveau jeu) : pas de fausse absence', () => {
  const etat = det.creerEtat();
  rejouer(etat, scenario(10, T0));
  const r = rejouer(etat, scenario(10, T0 + 26 * 3600000));
  assert.deepEqual(r, []);
});

test('line protocol', () => {
  const v = det.valider(...Object.values(msg('lum-z1-01', T0, { p: 56.8 })));
  assert.equal(det.ligneMesure(v.mesure),
    `eclairage,luminaire=lum-z1-01,zone=Z1 etat=1i,puissance_w=56.8,luminosite_lux=150 ${T0}`);
  const l = det.ligneAlerte({ type: 'panne', phase: 'debut', luminaire: 'lum-z1-01', zone: 'Z1', t: T0, message: 'a "b" c', valeur: 0.2 });
  assert.equal(l, `alertes,type=panne,phase=debut,luminaire=lum-z1-01,zone=Z1 message="a \\"b\\" c",nombre=1i,valeur=0.2 ${T0}`);
  assert.match(det.ligneRejet('json_invalide', 'campus/x', 'a b', T0), /^rejets,raison=json_invalide sujet="campus\/x",brut="a b" \d+$/);
});

test('configuration par variables d\'environnement', () => {
  const c = det.configDepuisEnv({ SEUIL_PANNE_W: '12', LUMINAIRES: 'lum-z1-01:Z1,lum-z3-01:Z3' });
  assert.equal(c.panneSeuilW, 12);
  assert.deepEqual(c.luminaires, { 'lum-z1-01': 'Z1', 'lum-z3-01': 'Z3' });
  assert.throws(() => det.configDepuisEnv({ SEUIL_PANNE_W: 'abc' }));
});

/* ---------- Test de bout en bout sur les jeux du générateur officiel ---------- */
// Pour plusieurs graines, on génère un jeu de données, on le rejoue dans la logique
// et on compare les situations détectées avec la solution du générateur.
const GENERATEUR = path.join(__dirname, '..', '..', 'rejeu', 'generer_donnees.py');
const PYTHON = process.env.PYTHON || 'python3';
const GRAINES = (process.env.GRAINES || '1,2,3,7,42,123,2026,7392').split(',').map(Number);

function pythonDisponible() {
  try { execFileSync(PYTHON, ['--version'], { stdio: 'ignore' }); return true; } catch { return false; }
}

function lireCsv(fichier) {
  const [entete, ...lignes] = fs.readFileSync(fichier, 'utf8').trim().split(/\r?\n/);
  const cles = entete.split(',');
  return lignes.map((l) => Object.fromEntries(l.split(',').map((v, i) => [cles[i], v])));
}

test('jeux générés : chaque anomalie insérée est détectée, une seule fois, sans faux positif',
  { skip: !pythonDisponible() && 'python3 absent' }, () => {
    const dir = fs.mkdtempSync(path.join(os.tmpdir(), 'sc-'));
    for (const graine of GRAINES) {
      const csv = path.join(dir, `d${graine}.csv`);
      const sortie = execFileSync(PYTHON, [GENERATEUR, '--cas', 'eclairage', '--graine', String(graine), '--sortie', csv, '--solution'], { encoding: 'utf8' });
      const attendu = {
        hors_plage: /Allumé hors plage \((lum-[^)]+)\)/.exec(sortie)[1],
        panne: /Panne présumée \((lum-[^)]+)\)/.exec(sortie)[1],
        absence: /Luminaire muet \((lum-[^)]+)\)/.exec(sortie)[1],
        valeur_impossible: /Valeur aberrante \((lum-[^)]+)\)/.exec(sortie)[1],
      };
      const etat = det.creerEtat();
      const debuts = [];
      for (const r of lireCsv(csv)) {
        const charge = JSON.stringify({ horodatage: r.horodatage, luminaire: r.luminaire, zone: r.zone, etat: parseInt(r.etat, 10), puissance_w: parseFloat(r.puissance_w), luminosite_lux: parseFloat(r.luminosite_lux) });
        const v = det.valider(`campus/${r.zone.toLowerCase()}/eclairage/${r.luminaire}`, charge);
        assert.ok(v.ok, `graine ${graine} : ${v.raison}`);
        debuts.push(...det.traiter(etat, v.mesure, cfg).evenements.filter((e) => e.phase === 'debut'));
      }
      const obtenu = Object.fromEntries(debuts.map((e) => [e.type, e.luminaire]));
      assert.equal(debuts.length, 4, `graine ${graine} : ${JSON.stringify(debuts.map((e) => [e.type, e.luminaire, e.horodatage]))}`);
      assert.deepEqual(obtenu, attendu, `graine ${graine}`);
    }
  });
