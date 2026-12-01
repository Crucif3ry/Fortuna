# Fortuna

Qui achète quoi ? Fortuna rassemble les **déclarations boursières officielles** des élus, investisseurs et
dirigeants des **États-Unis, du Canada, de France et d'Italie** :

- **STOCK Act** : transactions des membres du Congrès US (Chambre via House Clerk, Sénat via eFD) ;
- **SEC 13F** : portefeuilles trimestriels (Buffett, Burry, Ackman, Fairfax/Prem Watsa, Carmignac…) ;
- **SEC Form 4** : opérations des dirigeants (Musk, Bezos, Zuckerberg, Huang…) ;
- **HATVP** : participations financières déclarées par les députés, sénateurs, ministres et eurodéputés français ;
- **AMF** : déclarations des dirigeants (connecteur expérimental, désactivé par défaut).

Toutes les sources sont **gratuites, publiques et sans clé**. Les données sont stockées dans PostgreSQL puis
affichées :

- un profil par personne : camembert du portefeuille, valorisation totale, performance totale et par action,
  répartition sectorielle, historique des achats/ventes, déclarations de portefeuille, liens vers les sources ;
- une page par action : cours, détenteurs, transactions déclarées ;
- une recherche **par nom** ou **par action détenue** (« alphabet » → tous les détenteurs de GOOGL et GOOG) ;
- des comptes utilisateurs : devise (USD/EUR/CAD), thème clair/sombre, pays par défaut, masquage des petites
  lignes, personnes suivies.

## Démarrage

```bash
cp .env.example .env
sed -i "s/^JWT_SECRET=.*/JWT_SECRET=$(openssl rand -hex 32)/" .env
# renseigner SEC_USER_AGENT avec un nom et un e-mail de contact (exigé par la SEC)
docker compose up -d --build
```

Ouvrir <http://localhost:8080>. Les collecteurs démarrent immédiatement puis suivent leur planning cron.
Le service `market` recalcule les portefeuilles dès que de nouvelles déclarations arrivent.

Collecte manuelle :

```bash
docker compose run --rm collector-sec python -m collector run sec_13f sec_form4
docker compose run --rm collector-us python -m collector run us_house us_senate
docker compose run --rm market python -m market pipeline
```

## Architecture

| Service | Rôle |
|---|---|
| `gateway` | nginx : sert le frontend React et route `/api` → `api`, `/auth` → `auth` |
| `api` | FastAPI en lecture : personnes, positions, secteurs, transactions, recherche, détenteurs |
| `auth` | FastAPI : inscription/connexion (argon2 + JWT), profil, réglages, favoris |
| `collector-us` / `collector-sec` / `collector-eu` | une image, plusieurs instances : une par famille de sources |
| `market` | ticker (OpenFIGI), secteur (SIC SEC), cours et splits (Yahoo / Stooq), change, calcul des performances |
| `migrate` | applique `db/migrations` au démarrage |
| `postgres` | base de données |

Détails techniques, conventions et pièges : voir [CLAUDE.md](CLAUDE.md).

## Limites

- Le STOCK Act ne déclare que des **fourchettes** de montant : quantités, prix de revient et performances
  sont des estimations (milieu de fourchette ÷ cours du jour).
- Les déclarations papier scannées (House, Sénat) ne sont pas exploitées.
- Canada et Italie n'offrent pas d'API officielle gratuite pour les élus ni pour les déclarations
  d'initiés (SEDI, CONSOB) : ces pays sont couverts via les gestionnaires qui déposent des 13F à la SEC.
- La HATVP publie des **photos** de patrimoine (pas de transactions) ; seules les sociétés reconnues dans
  `services/collector/collector/companies_eu.yaml` sont valorisées au cours de bourse.

Ceci n'est pas un conseil en investissement.
