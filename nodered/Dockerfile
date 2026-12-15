# Image Node-RED de la plateforme : version figée + configuration versionnée intégrée.
FROM nodered/node-red:4.0.9-22

LABEL org.opencontainers.image.title="smart-campus-nodered" \
      org.opencontainers.image.description="Traitement et détection d'anomalies — Smart Campus (cas éclairage)"

# Configuration de référence (lecture seule pour l'utilisateur node-red)
COPY --chown=root:root settings.js flows.json flows_cred.json /config/
COPY --chown=root:root lib/ /config/lib/
COPY --chown=root:root --chmod=755 demarrage.sh /usr/local/bin/demarrage.sh

# Le script d'entrée de l'image passe $FLOWS en argument : on pointe vers le flux versionné.
ENV FLOWS=/config/flows.json

# /data (volume) ne contient que l'état d'exécution : contexte persistant, caches.
ENTRYPOINT ["/usr/local/bin/demarrage.sh"]
CMD ["--settings", "/config/settings.js"]

HEALTHCHECK --interval=10s --timeout=5s --start-period=20s --retries=6 \
  CMD node -e "require('http').get('http://127.0.0.1:1880/sante',r=>process.exit(r.statusCode===200?0:1)).on('error',()=>process.exit(1))"
