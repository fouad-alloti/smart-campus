/**
 * Réglages Node-RED de la plateforme Smart Campus (versionnés).
 * Aucun secret ici : identifiants MQTT et jeton InfluxDB arrivent par variables
 * d'environnement (fichier .env, non versionné).
 */
const path = require('path');
const detection = require(path.join(__dirname, 'lib', 'detection.js'));

const editeur = process.env.NODERED_EDITOR === 'true';

module.exports = {
  // Flux et « identifiants » versionnés dans l'image (/config) ; /data ne garde que l'état d'exécution.
  flowFile: path.join(__dirname, 'flows.json'),
  // flows_cred.json ne contient que des références ${VARIABLE} : pas besoin de le chiffrer.
  credentialSecret: false,
  flowFilePretty: true,

  uiPort: Number(process.env.PORT) || 1880,
  // L'éditeur n'est activé qu'à la demande (NODERED_EDITOR=true) et n'est publié que sur 127.0.0.1.
  // La configuration de référence reste celle du dépôt : on ne « répare » pas à la main.
  httpAdminRoot: editeur ? '/' : false,
  httpNodeRoot: '/', // point de santé GET /sante

  functionGlobalContext: {
    detection,
    config: detection.configDepuisEnv(process.env),
  },
  // « memory » par défaut (porte la bibliothèque ci-dessus) ; « fichier » pour l'état de détection,
  // qui survit ainsi à un redémarrage du conteneur.
  contextStorage: {
    default: { module: 'memory' },
    fichier: { module: 'localfilesystem', config: { flushInterval: 10 } },
  },

  logging: { console: { level: 'info', metrics: false, audit: false } },
  diagnostics: { enabled: false, ui: false },
  runtimeState: { enabled: false, ui: false },
  externalModules: { autoInstall: false, palette: { allowInstall: false }, modules: { allowInstall: false } },
  editorTheme: { projects: { enabled: false }, tours: false, palette: { editable: false } },
  functionExternalModules: false,
};
