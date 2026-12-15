# Raccourcis (facultatifs) : chaque cible appelle les scripts documentés dans le README.
.PHONY: demarrer rejeu nouveau alertes sante analyse test recette journaux arreter nettoyer

demarrer:            ## secrets + images + services (une commande)
	./scripts/demarrer.sh

rejeu:               ## rejoue donnees/donnees.csv (le génère s'il manque)
	./scripts/rejouer.sh

nouveau:             ## nouveau jeu de données (horodatages = maintenant), base vidée, rejeu
	./scripts/rejouer.sh --nouveau

alertes:             ## alertes MQTT en direct (compte superviseur, lecture seule)
	./scripts/ecouter_alertes.sh

sante:               ## compteurs de la détection
	docker compose exec -T nodered node -e "require('http').get('http://127.0.0.1:1880/sante',r=>r.pipe(process.stdout))"; echo

analyse:             ## statistiques du jeu de données (justification des seuils)
	docker compose run --rm --no-deps rejeu python analyse/explorer_donnees.py /donnees/donnees.csv

test:                ## tests unitaires de la détection
	node --test nodered/test/*.test.js

recette:             ## recette de bout en bout (plateforme démarrée)
	python3 tests/e2e.py

journaux:
	docker compose logs -f --tail 50

arreter:
	docker compose down

nettoyer:            ## arrêt + suppression des volumes (base, état)
	docker compose down -v
