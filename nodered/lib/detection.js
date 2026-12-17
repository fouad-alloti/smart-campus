'use strict';
/**
 * Smart Campus — cas B (éclairage extérieur).
 * Logique de traitement isolée de Node-RED pour pouvoir la tester (node --test).
 *
 *  - valider()   : décodage + vérification d'un message MQTT (sujet + JSON) ;
 *  - traiter()   : détection des situations anormales, avec une machine à états
 *                  par luminaire et par type de situation (une alerte par situation) ;
 *  - ligne*()    : conversion en « line protocol » InfluxDB.
 *
 * Horloge de référence : l'horodatage des MESURES, jamais l'horloge de la machine.
 * Le « filigrane » (watermark) est l'horodatage le plus récent reçu, tous luminaires
 * confondus. Un luminaire est déclaré muet quand le filigrane dépasse sa dernière
 * mesure de plus de `absenceMin` minutes. Ce choix rend la détection indépendante
 * de la vitesse du rejeu (x1, x600 ou sans attente).
 */

const MINUTE = 60 * 1000;

const CONFIG_DEFAUT = Object.freeze({
  // inventaire attendu : un luminaire qui n'émet jamais est aussi détecté
  luminaires: { 'lum-z1-01': 'Z1', 'lum-z1-02': 'Z1', 'lum-z2-01': 'Z2', 'lum-z2-02': 'Z2' },
  plageDebutH: 18,         // allumage prévu (UTC)
  plageFinH: 6,            // extinction prévue (UTC)
  absenceMin: 20,          // 4 mesures manquées (pas nominal 5 min)
  panneSeuilW: 0.1,         // allumé mais < 10 W => panne présumée
  panneConfirmation: 2,    // mesures consécutives avant d'alerter
  horsPlageConfirmation: 2,
  puissanceMaxW: 150,      // au-delà : valeur physiquement impossible
  luxMax: 150000,          // plein soleil ~ 100 000 lux
  reinitialisationH: 6,    // un recul du temps > 6 h = nouveau rejeu : on repart à zéro
});

function nombreEnv(env, cle, defaut) {
  const v = env[cle];
  if (v === undefined || v === '') return defaut;
  const n = Number(v);
  if (!Number.isFinite(n)) throw new Error(`variable ${cle} invalide : ${v}`);
  return n;
}

/** Construit la configuration à partir des variables d'environnement (docker-compose.yml). */
function configDepuisEnv(env = process.env) {
  const c = { ...CONFIG_DEFAUT };
  if (env.LUMINAIRES) {
    // format : lum-z1-01:Z1,lum-z1-02:Z1,...
    c.luminaires = {};
    for (const paire of env.LUMINAIRES.split(',')) {
      const [id, zone] = paire.trim().split(':');
      if (id && zone) c.luminaires[id] = zone;
    }
  }
  c.plageDebutH = nombreEnv(env, 'PLAGE_DEBUT_H', c.plageDebutH);
  c.plageFinH = nombreEnv(env, 'PLAGE_FIN_H', c.plageFinH);
  c.absenceMin = nombreEnv(env, 'SEUIL_ABSENCE_MIN', c.absenceMin);
  c.panneSeuilW = nombreEnv(env, 'SEUIL_PANNE_W', c.panneSeuilW);
  c.panneConfirmation = nombreEnv(env, 'CONFIRMATION_PANNE', c.panneConfirmation);
  c.horsPlageConfirmation = nombreEnv(env, 'CONFIRMATION_HORS_PLAGE', c.horsPlageConfirmation);
  c.puissanceMaxW = nombreEnv(env, 'SEUIL_PUISSANCE_MAX_W', c.puissanceMaxW);
  c.luxMax = nombreEnv(env, 'SEUIL_LUX_MAX', c.luxMax);
  return Object.freeze(c);
}

/* ------------------------------------------------------------------ */
/* 1. Décodage et validation                                           */
/* ------------------------------------------------------------------ */

const RE_SUJET = /^campus\/(z\d+)\/eclairage\/(lum-z\d+-\d{2})$/;
const RE_HORODATAGE = /^\d{4}-\d{2}-\d{2}T\d{2}:\d{2}:\d{2}(\.\d+)?Z$/;

/**
 * @returns {{ok: true, mesure: object} | {ok: false, raison: string}}
 * mesure = { t (ms epoch), horodatage, luminaire, zone, etat, puissance_w, luminosite_lux }
 */
function valider(sujet, charge) {
  const m = RE_SUJET.exec(sujet || '');
  if (!m) return { ok: false, raison: 'sujet_invalide' };

  let o = charge;
  if (Buffer.isBuffer(o)) o = o.toString('utf8');
  if (typeof o === 'string') {
    try { o = JSON.parse(o); } catch (e) { return { ok: false, raison: 'json_invalide' }; }
  }
  if (o === null || typeof o !== 'object' || Array.isArray(o)) return { ok: false, raison: 'json_invalide' };

  for (const champ of ['horodatage', 'luminaire', 'zone', 'etat', 'puissance_w', 'luminosite_lux']) {
    if (!(champ in o)) return { ok: false, raison: `champ_manquant_${champ}` };
  }
  if (typeof o.horodatage !== 'string' || !RE_HORODATAGE.test(o.horodatage)) return { ok: false, raison: 'horodatage_invalide' };
  const t = Date.parse(o.horodatage);
  if (!Number.isFinite(t)) return { ok: false, raison: 'horodatage_invalide' };
  if (typeof o.luminaire !== 'string' || o.luminaire !== m[2]) return { ok: false, raison: 'luminaire_incoherent' };
  if (typeof o.zone !== 'string' || o.zone.toLowerCase() !== m[1]) return { ok: false, raison: 'zone_incoherente' };
  if (!Number.isInteger(o.etat)) return { ok: false, raison: 'etat_invalide' };
  if (typeof o.puissance_w !== 'number' || !Number.isFinite(o.puissance_w)) return { ok: false, raison: 'puissance_invalide' };
  if (typeof o.luminosite_lux !== 'number' || !Number.isFinite(o.luminosite_lux)) return { ok: false, raison: 'luminosite_invalide' };

  return {
    ok: true,
    mesure: {
      t, horodatage: o.horodatage, luminaire: o.luminaire, zone: o.zone.toUpperCase(),
      etat: o.etat, puissance_w: o.puissance_w, luminosite_lux: o.luminosite_lux,
    },
  };
}

/* ------------------------------------------------------------------ */
/* 2. Détection                                                        */
/* ------------------------------------------------------------------ */

function creerEtat() {
  return { filigrane: null, debutFlux: null, luminaires: {}, compteurs: { mesures: 0, rejets: 0, alertes: 0 } };
}

function prevuAllume(tMs, cfg) {
  const h = new Date(tMs).getUTCHours();
  return cfg.plageDebutH > cfg.plageFinH
    ? (h >= cfg.plageDebutH || h < cfg.plageFinH)   // plage qui passe minuit (18 h -> 6 h)
    : (h >= cfg.plageDebutH && h < cfg.plageFinH);
}

function valeurImpossible(m, cfg) {
  if (m.etat !== 0 && m.etat !== 1) return `etat=${m.etat} (attendu 0 ou 1)`;
  if (m.puissance_w < 0 || m.puissance_w > cfg.puissanceMaxW) return `puissance ${m.puissance_w} W hors [0, ${cfg.puissanceMaxW}]`;
  if (m.luminosite_lux < 0 || m.luminosite_lux > cfg.luxMax) return `luminosité ${m.luminosite_lux} lx hors [0, ${cfg.luxMax}]`;
  return null;
}

function lum(etat, id, zone) {
  if (!etat.luminaires[id]) {
    etat.luminaires[id] = { zone, derniere: null, situations: {} };
  }
  return etat.luminaires[id];
}

const iso = (t) => new Date(t).toISOString().replace('.000Z', 'Z');

function evenement(type, phase, id, zone, t, message, extra = {}) {
  return { type, phase, luminaire: id, zone, t, horodatage: iso(t), message, ...extra };
}

/**
 * Suit une situation « durable » (hors plage, panne) : début après `confirmation`
 * mesures anormales consécutives, fin à la première mesure normale.
 */
function suivre(l, type, anormal, confirmation, m, messageDebut, evts) {
  const s = l.situations[type] || (l.situations[type] = { actif: false, n: 0, premier: null, debut: null });
  if (anormal) {
    s.n += 1;
    if (s.n === 1) s.premier = m.t;
    if (!s.actif && s.n >= confirmation) {
      s.actif = true;
      s.debut = s.premier;
      evts.push(evenement(type, 'debut', m.luminaire, m.zone, s.debut, messageDebut,
        { valeur: m.puissance_w, detecte_a: m.horodatage }));
    }
  } else {
    if (s.actif) {
      evts.push(evenement(type, 'fin', m.luminaire, m.zone, m.t, `fin de situation « ${type} »`,
        { valeur: m.puissance_w, duree_min: Math.round((m.t - s.debut) / MINUTE) }));
    }
    s.actif = false; s.n = 0; s.premier = null; s.debut = null;
  }
}

/** Vérifie, au filigrane courant, les luminaires silencieux (inventaire + luminaires vus). */
function verifierAbsences(etat, cfg, evts) {
  const ref = etat.filigrane;
  if (ref === null) return;
  const ids = new Set([...Object.keys(cfg.luminaires), ...Object.keys(etat.luminaires)]);
  for (const id of ids) {
    const l = lum(etat, id, cfg.luminaires[id] || (etat.luminaires[id] && etat.luminaires[id].zone) || '?');
    const derniere = l.derniere !== null ? l.derniere : etat.debutFlux;
    const s = l.situations.absence || (l.situations.absence = { actif: false, debut: null });
    if (!s.actif && ref - derniere >= cfg.absenceMin * MINUTE) {
      s.actif = true;
      s.debut = derniere;
      const depuis = l.derniere !== null ? `dernière mesure ${iso(derniere)}` : 'aucune mesure reçue';
      evts.push(evenement('absence', 'debut', id, l.zone, derniere,
        `luminaire muet : pas de mesure depuis ${Math.round((ref - derniere) / MINUTE)} min (${depuis})`,
        { detecte_a: iso(ref) }));
    }
  }
}

/**
 * Traite une mesure validée. Modifie `etat` (à conserver entre deux messages).
 * @returns {{evenements: object[], stocker: boolean, doublon: boolean, reinitialise: boolean}}
 */
function traiter(etat, m, cfg = CONFIG_DEFAUT) {
  const evts = [];
  let reinitialise = false;

  // Nouveau flux : le temps recule fortement (nouveau rejeu du même fichier) ou bondit en avant
  // d'au moins le seuil d'absence (TOUS les luminaires se sont tus : interruption globale, nouveau
  // jeu de données). Ce n'est pas la panne d'un luminaire : on repart d'un état vierge.
  const recul = etat.filigrane !== null && m.t < etat.filigrane - cfg.reinitialisationH * 60 * MINUTE;
  const bond = etat.filigrane !== null && m.t - etat.filigrane >= cfg.absenceMin * MINUTE;
  if (recul || bond) {
    const compteurs = etat.compteurs;
    Object.assign(etat, creerEtat(), { compteurs });
    reinitialise = true;
  }
  if (etat.debutFlux === null) etat.debutFlux = m.t;

  const l = lum(etat, m.luminaire, m.zone);
  l.zone = m.zone;

  // Doublon ou message en retard pour ce luminaire : on le stocke (écriture idempotente)
  // mais il ne participe pas à la détection.
  if (l.derniere !== null && m.t <= l.derniere) {
    return { evenements: evts, stocker: true, doublon: true, reinitialise };
  }

  // Retour d'un luminaire muet
  const abs = l.situations.absence;
  if (abs && abs.actif) {
    evts.push(evenement('absence', 'fin', m.luminaire, m.zone, m.t,
      `luminaire de nouveau joignable après ${Math.round((m.t - abs.debut) / MINUTE)} min`,
      { duree_min: Math.round((m.t - abs.debut) / MINUTE) }));
    abs.actif = false; abs.debut = null;
  }

  l.derniere = m.t;
  if (etat.filigrane === null || m.t > etat.filigrane) etat.filigrane = m.t;
  etat.compteurs.mesures += 1;

  const impossible = valeurImpossible(m, cfg);
  let stocker = true;
  if (impossible) {
    // ponctuelle : une alerte par mesure aberrante, mesure écartée des graphiques
    evts.push(evenement('valeur_impossible', 'debut', m.luminaire, m.zone, m.t,
      `valeur impossible : ${impossible}`, { valeur: m.puissance_w }));
    stocker = false;
  } else {
    suivre(l, 'hors_plage', m.etat === 1 && !prevuAllume(m.t, cfg), cfg.horsPlageConfirmation, m,
      `allumé hors de la plage prévue (${cfg.plageDebutH} h - ${cfg.plageFinH} h UTC)`, evts);
    suivre(l, 'panne', m.etat === 1 && m.puissance_w < cfg.panneSeuilW, cfg.panneConfirmation, m,
      `panne présumée : état allumé mais ${m.puissance_w} W (< ${cfg.panneSeuilW} W)`, evts);
  }

  verifierAbsences(etat, cfg, evts);
  etat.compteurs.alertes += evts.filter((e) => e.phase === 'debut').length;
  return { evenements: evts, stocker, doublon: false, reinitialise };
}

/* ------------------------------------------------------------------ */
/* 3. Line protocol InfluxDB (précision : ms)                          */
/* ------------------------------------------------------------------ */

const echapTag = (s) => String(s).replace(/[,= ]/g, (c) => `\\${c}`);
const echapChaine = (s) => `"${String(s).replace(/\\/g, '\\\\').replace(/"/g, '\\"')}"`;

function ligneMesure(m) {
  return `eclairage,luminaire=${echapTag(m.luminaire)},zone=${echapTag(m.zone)} `
    + `etat=${m.etat}i,puissance_w=${Number(m.puissance_w)},luminosite_lux=${Number(m.luminosite_lux)} ${m.t}`;
}

function ligneAlerte(e) {
  const champs = [`message=${echapChaine(e.message)}`, 'nombre=1i'];
  if (e.valeur !== undefined) champs.push(`valeur=${Number(e.valeur)}`);
  if (e.duree_min !== undefined) champs.push(`duree_min=${Number(e.duree_min)}`);
  if (e.detecte_a !== undefined) champs.push(`detecte_a=${echapChaine(e.detecte_a)}`);
  return `alertes,type=${echapTag(e.type)},phase=${echapTag(e.phase)},luminaire=${echapTag(e.luminaire)},zone=${echapTag(e.zone)} `
    + `${champs.join(',')} ${e.t}`;
}

function ligneRejet(raison, sujet, brut, tMs) {
  const texte = (Buffer.isBuffer(brut) ? brut.toString('utf8') : typeof brut === 'string' ? brut : JSON.stringify(brut)) || '';
  return `rejets,raison=${echapTag(raison)} sujet=${echapChaine(sujet || '')},brut=${echapChaine(texte.slice(0, 500))} ${tMs}`;
}

module.exports = {
  CONFIG_DEFAUT, configDepuisEnv, valider, creerEtat, traiter, prevuAllume, valeurImpossible,
  ligneMesure, ligneAlerte, ligneRejet,
};
