# Baladiya-Trust — Étudiant 5 : intégration et tableau de bord

DS2 — Track 4 — ISG Tunis. Branche de contribution : `feature/dashboard-realtime`.

## Architecture

Streamlit interroge Django via GraphQL et JWT, affiche les résultats avec Plotly et Folium, et utilise les notifications Channels/Redis pour demander une nouvelle lecture. Une actualisation périodique de secours est prévue. Django envoie les alertes HIGH/CRITICAL à un webhook n8n authentifié. PostgreSQL est la source des données.

## Démarrage local avec Docker

Depuis la racine du dépôt, avec Docker Desktop démarré et un fichier `.env` local configuré à partir de `.env.example` (ne jamais versionner de secrets) :

```powershell
docker compose -f docker-compose.yml -f docker-compose.student5.yml up -d db redis n8n-boundary
docker compose -f docker-compose.yml -f docker-compose.student5.yml build backend
docker compose -f docker-compose.yml -f docker-compose.student5.yml up -d --no-deps --no-build backend dashboard
docker compose -f docker-compose.yml -f docker-compose.student5.yml ps
```

Si l'image `baladiya-student5:local` existe et correspond au code courant, la reconstruction n'est pas nécessaire. Ne pas utiliser `down -v` sur une base contenant les données de démonstration. Docker Compose >= 2.24.4 est requis par les balises de fusion de la configuration complémentaire. L'overlay ne démarre pas automatiquement les services gRPC, Agent ou blockchain des autres étudiants.

* Dashboard : http://127.0.0.1:8501
* Django : http://127.0.0.1:8000
* n8n : http://127.0.0.1:5678

Sur une nouvelle base, créer un compte de démonstration via `docker compose -f docker-compose.yml -f docker-compose.student5.yml exec backend python manage.py createsuperuser`, puis charger les données de démonstration convenues avec l'équipe. Les données saisies précédemment sur le poste local ne sont pas incluses dans le code Git.

## Interfaces et variables

* `POST /api/auth/login/` : jeton JWT d'accès ; `GET /api/auth/me/` : profil.
* `POST /graphql/` : en-tête `Authorization: Bearer <access\_token>` ; authentification par session également prévue avec CSRF.
* `ws://127.0.0.1:8000/ws/events/<municipality\_id>/` : même en-tête JWT et origine autorisée. Dans Compose, Streamlit utilise le nom de service `backend`.
* `POST /webhook/baladiya-anomaly` : webhook n8n, en-tête `X-Baladiya-Token`.
* `CHANNEL\_REDIS\_URL` : `redis://127.0.0.1:6379/0` en local ; `redis://redis:6379/0` dans Compose.
* `DASHBOARD\_API\_URL`, `DASHBOARD\_WS\_URL`, `DASHBOARD\_WS\_ORIGIN` : adresses du backend ; l'overlay fournit les valeurs internes Docker.
* `N8N\_ALERT\_URL` : `http://127.0.0.1:5678/webhook/baladiya-anomaly` en local ; URL interne `http://n8n-boundary:5678/webhook/baladiya-anomaly` dans Compose.
* `N8N\_ALERT\_TOKEN` : secret aléatoire local, identique à la credential Header Auth n8n.

Exemple de requête GraphQL (pagination limitée à 100 municipalités par appel) :

```graphql
query {
  municipalities(limit: 1, offset: 0) {
    id name
    budgets { fiscalYear totalEnvelopeTnd }
    projects { projectCode status overallProgressPct anomalies { severity anomalyScore } }
  }
}
```

Les requêtes détaillées `DIRECTORY`, `DETAIL` et `OPERATIONS` sont dans `dashboard/streamlit\_command\_center.py`. Les DataLoaders sont associés à la requête. Le périmètre proposé est municipal pour COOP\_MEMBER et AGENT\_SERVICE, régional pour REGIONAL\_AUDITOR, global pour NATIONAL\_ADMIN et superutilisateur. Les détails agent/approbations sont réservés aux rôles opérationnels autorisés. Cette politique GraphQL doit être harmonisée avec les API REST par l'équipe.

## Événements temps réel

Format : `{"event":"project.progress.updated","municipality\_id":1,"timestamp":"<ISO-8601>"}`. Événements publiés par les signaux Django : `proposal.created`, `project.progress.updated`, `inspection.received`, `anomaly.detected`, `agent.status.updated`. `settlement.confirmed` est prévu au contrat mais doit encore être raccordé au service blockchain après validation effective de la transaction. Aucun paiement n'est déclenché par le dashboard.

## Workflow n8n

Importer `workflows/baladiya\_anomaly\_alert.json`, créer une credential Header Auth (`X-Baladiya-Token`), enregistrer le même secret dans `.env` et publier le workflow. Le webhook accepte POST uniquement. Le résultat est enregistré dans l'historique des exécutions n8n ; aucun e-mail externe n'est envoyé. Les notifications sont best effort, sans garantie de livraison ni file de reprise durable.

## Résultats observés le 8 décembre 2026

|Contrôle|Résultat|
|-|-|
|Tests GraphQL JWT/RBAC/pagination/DataLoader|11/11 réussis, 33,917 s|
|SQL municipalités/budgets|2 requêtes pour 1, 2 et 3 municipalités (hors authentification)|
|Redis|Envoi/réception de message réussi|
|WebSocket serveur|Connexion JWT et réception de `project.progress.updated` réussies ; refus anonyme testé|
|WebSocket client Python local|Connexion réussie pour la municipalité 1|
|n8n|Rejeu de l'anomalie de démonstration accepté : HIGH, score 0,65|
|Docker|Image construite ; backend, dashboard, db, redis et n8n démarrés|
|Dashboard Docker|Lecture GraphQL et affichage des indicateurs Kasserine vérifiés|

Commande de reproduction des tests GraphQL : `python backend/manage.py test tunisovereign\_core.test\_graphql\_security -v 2` depuis la racine dans un environnement local configuré. Cette mesure N+1 concerne uniquement les budgets, pas l'ensemble du schéma.

## Démonstration et limites

Sélectionner Kasserine - Demo : budget 500 000 DT, 2 propositions, 1 projet, 1 anomalie ; avancement attendu du projet 30 %, tranche de 2 000 DT en attente d'approbation. Ces valeurs proviennent des données de démonstration enregistrées, et non de travaux réels. Les coordonnées simulées sont explicitement signalées. Les reçus blockchain sont des données lues depuis Django, non vérifiées par Streamlit ; aucun reçu n'a été créé pour simuler un paiement.

À l'état de la dernière capture : la carte Folium reste à confirmer visuellement ; le dashboard affiche le mode de secours avec lecture toutes les 30 secondes, malgré les tests WebSocket réussis côté serveur et client Python local. La connexion WebSocket intégrée au dashboard Docker reste à valider. La protection CSRF après modification des URLs, les limites globales de complexité GraphQL et les intégrations gRPC/Agent/blockchain de bout en bout nécessitent une validation complémentaire. Les tests effectués ne constituent pas un audit de sécurité. Les ports PostgreSQL et Redis de la configuration d'origine sont exposés sur l'hôte : limiter leur exposition pour un déploiement autre que la démonstration locale.

Ne pas inclure de mot de passe, jeton, fichier `.env` ni capture contenant des secrets dans Git. La Pull Request doit cibler `integration` et être relue par l'étudiant responsable de l'intégration.



\## Final integration validation



\- Folium map successfully displayed inside Docker.

\- Plotly charts successfully displayed.

\- Authenticated WebSocket connection validated.

\- Redis read timeout issue resolved using socket\_timeout=None.

\- Real-time event reception successfully validated.

\- Automatic fallback refresh remains available.

\- Blockchain confirmation event integration remains pending.



