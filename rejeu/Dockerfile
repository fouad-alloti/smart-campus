# Outils de rejeu : générateur de données, rejeu MQTT, exploration des données.
FROM python:3.12.8-slim

ENV PYTHONDONTWRITEBYTECODE=1 PYTHONUNBUFFERED=1
RUN pip install --no-cache-dir paho-mqtt==2.1.0

WORKDIR /app
COPY rejeu/generer_donnees.py rejeu/rejeu.py ./
COPY analyse/explorer_donnees.py ./analyse/

# Utilisateur non privilégié par défaut (docker-compose impose l'UID de l'hôte)
USER 1000:1000
CMD ["python", "rejeu.py", "--help"]
