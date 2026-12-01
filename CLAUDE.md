# CLAUDE.md — Fortuna

Fortuna collecte les **déclarations officielles** d'achats/ventes d'actions et de portefeuilles de personnes
influentes (élus, investisseurs, dirigeants) aux **États-Unis, Canada, France et Italie**, les stocke dans
**PostgreSQL**, calcule portefeuilles / valorisation / performance, et les affiche dans une app web
(profils avec camembert, historique, secteurs, recherche par nom ou par action, comptes utilisateurs).

Langue du projet : **français** (UI, commentaires, messages de log). Code et identifiants en anglais.

## Architecture (docker compose)

```
gateway (nginx + React build)  :8080   /api/* -> api:8000   /auth/* -> auth:8001   /* -> SPA
api            services/api        FastAPI, lecture seule (profils, positions, secteurs, recherche, détenteurs)
auth           services/auth       FastAPI, comptes (argon2 + JWT HS256), réglages, personnes suivies
collector-us   services/collector  SOURCES=us_house,us_senate      (STOCK Act)
collector-sec  services/collector  SOURCES=sec_13f,sec_form4       (SEC EDGAR)
collector-eu   services/collector  SOURCES=fr_hatvp[,fr_amf]       (HATVP, AMF expérimental)
market         services/market     OpenFIGI, secteurs SEC, cours Yahoo/Stooq, change, splits, calcul
migrate        image market        applique db/migrations/*.sql puis s'arrête
postgres       postgres:16
common         services/common     package partagé fortuna_common (config, DB, HTTP rate-limité, store)
frontend       services/frontend   React 18 + Vite + TS + Recharts (servi par gateway)
```

Les services ne s'appellent pas entre eux : ils communiquent **par la base**. `market` surveille
`ingest_runs` (toutes les `WATCH_MINUTES`) et recalcule dès qu'un collecteur a inséré des lignes.

### Flux de données
1. Collecteur : télécharge la source officielle → parse → `persons`/`person_identifiers`,
   `securities`, `transactions` (opérations) ou `holdings` (photos de portefeuille). Idempotent :
   `ingested_documents` (doc déjà traité) + contraintes `UNIQUE(source, source_ref[, line_no])`.
2. `market` : CUSIP→ticker (OpenFIGI, fusionne les doublons via `store.merge_securities`), secteur
   (SIC SEC → `fortuna_common/sectors.py`), cours/splits/devise (Yahoo, secours Stooq), taux de change.
3. `market/analytics.py` (fonctions pures) → `positions` + `person_stats`. Tout est converti en **USD** ;
   le frontend convertit dans la devise de l'utilisateur via `/api/fx`.

### Règles de calcul (market/analytics.py)
- **holdings** (sec_13f, fr_hatvp) : la dernière photo fait foi ; coût moyen reconstitué de photo en photo
  (prix implicite = valeur/quantité) ; titre absent d'une photo = position soldée. HATVP sans quantité :
  coût = valeur déclarée, valeur actuelle indexée sur le cours.
- **transactions** (us_house, us_senate, sec_form4, fr_amf) : rejeu chronologique au coût moyen pondéré ;
  quantité STOCK Act = milieu de fourchette ÷ cours du jour ; Form 4 : `shares_after` fait foi.
- Quantités ramenées à la base actuelle via `splits`. La photo prime sur les transactions pour un même titre.

## Sources (gratuites, publiques, officielles)

| Source | Connecteur | Données | Remarques |
|---|---|---|---|
| House Clerk (STOCK Act) | `us_house` | PTR, index annuel `{YEAR}FD.zip` + PDF | PDF électroniques seulement (DocID `2…`), scans ignorés |
| Senate eFD (STOCK Act) | `us_senate` | PTR HTML | acceptation CGU + CSRF ; rapports papier ignorés |
| SEC EDGAR 13F-HR | `sec_13f` | portefeuilles trimestriels | `<value>` en milliers avant le 2023-01-03 ; options/obligations exclues |
| SEC EDGAR Form 4 | `sec_form4` | opérations d'initiés | XML brut = `primaryDocument` sans préfixe `xslF345X0n/` |
| HATVP open data | `fr_hatvp` | participations financières (DI) | photos, pas de transactions ; rapprochement nom→ticker via `companies_eu.yaml` |
| AMF BDIF | `fr_amf` | déclarations dirigeants | **expérimental, désactivé** ; URL de listing non documentée (`AMF_LIST_URL`) |

- Investisseurs/dirigeants suivis : `services/collector/collector/registry.yaml` (`cik` connu ou
  `edgar_name` résolu via la recherche EDGAR ; entrée ignorée si introuvable). Les élus sont découverts
  automatiquement.
- Canada / Italie : pas d'API officielle gratuite pour les élus (Commissaire à l'éthique, Camera/Senato = PDF)
  ni pour SEDI / CONSOB internal dealing → couverts via les gestionnaires qui déposent des 13F à la SEC.
- SEC : `SEC_USER_AGENT` obligatoire ("Nom email"), ≤ 10 req/s (limites dans `fortuna_common/http.py`).

## Commandes

```bash
cp .env.example .env && sed -i "s/^JWT_SECRET=.*/JWT_SECRET=$(openssl rand -hex 32)/" .env
docker compose up -d --build                     # stack complète -> http://localhost:8080
docker compose run --rm collector-sec python -m collector run sec_13f   # collecte immédiate
docker compose run --rm market python -m market pipeline                 # enrichir + cours + calcul
docker compose run --rm market python -m market analytics                # recalcul seul
docker compose logs -f collector-us market
```

Développement local (Python ≥ 3.12, Node 22) :

```bash
python -m venv .venv && . .venv/bin/activate
pip install -e services/common -e "services/collector[test]" -e "services/market[test]" -e "services/api[test]" -e "services/auth[test]"
pytest services/collector services/market        # tests unitaires (parseurs, calcul) — sans DB
docker compose up -d postgres && pytest tests/integration   # bout en bout sur la base fortuna_test
python scripts/seed_demo.py [--purge]             # données FICTIVES pour travailler l'UI hors réseau
cd services/frontend && npm install && npm run dev   # Vite :5173, proxy /api /auth -> :8080
npm run typecheck
```

## Conventions

- **Nouvelle source** : `services/collector/collector/connectors/<pays>_<source>.py`, classe `Connector`
  avec `name`, `description`, `run() -> int`. Séparer **parseur pur** (testé sur fixture dans
  `services/collector/tests/fixtures/`) et téléchargement. Écrire via `fortuna_common.store`
  (`upsert_person`, `insert_transaction`, `insert_holding`, `mark_ingested`). L'enregistrer dans
  `collector/__main__.py::CONNECTORS` et dans `SOURCES` du compose. Ajouter son libellé dans
  `api/app/main.py::SOURCES` et `frontend/src/format.ts::SOURCE_LABEL`.
- **Schéma** : uniquement par nouveau fichier `db/migrations/NNN_nom.sql` idempotent (jamais modifier un
  fichier déjà appliqué). `persons.category` ∈ politician/investor/executive, `country` ∈ US/CA/FR/IT,
  `tx_type` ∈ BUY/SELL/EXCHANGE/GRANT/EXERCISE/GIFT/OTHER.
- SQL : SQLAlchemy Core + `text()` avec paramètres nommés, jamais de f-string avec des valeurs utilisateur
  (les f-strings ne servent qu'à assembler des fragments constants).
- Un document en erreur ne doit pas bloquer une collecte : `mark_ingested(..., "error", détail)` et continuer.
- `market_symbol` = symbole Yahoo (`BRK-B`, `MC.PA`, `ENI.MI`, `RY.TO`) via `store.market_symbol_for`.
- Frontend : appels uniquement via `src/api.ts` ; montants USD affichés avec `useSession().money()`
  (conversion devise utilisateur) ; montants natifs avec `fmtNative`. Graphiques : palette catégorielle
  `--series-1..8` dans l'ordre (validée daltonisme), au-delà de 8 → « Autres » ; type d'opération toujours
  icône + libellé, jamais la couleur seule. Thèmes clair/sombre via `data-theme` sur `<html>`.
- Auth : JWT `Authorization: Bearer`, `JWT_SECRET` ≥ 32 caractères obligatoire ; mots de passe argon2 ;
  limitation des tentatives (nginx + mémoire du service).
- Les performances sont des **estimations** (fourchettes STOCK Act) : toujours le signaler dans l'UI.

## Pièges connus

- Les PDF House papier (DocID ≠ `2…`) sont des scans : non parsés (marqués `skipped`).
- 13F : un même CUSIP apparaît sur plusieurs lignes (gestionnaires) → agrégé ; amendements `13F-HR/A` ignorés.
- Yahoo renvoie des cours ajustés des splits → les quantités historiques sont ajustées (`splits`).
- Yahoo Finance et Stooq bloquent souvent les IP de datacenter (HTTP 429 / connexion coupée) : en
  hébergement cloud, prévoir un autre fournisseur de cours. Sans cours, les 13F/HATVP sont valorisés à la
  valeur déclarée et les positions STOCK Act / Form 4 ne peuvent pas être valorisées.
- Premier passage : des milliers de CUSIP à associer ; sans clé OpenFIGI (~240 CUSIP/min) l'enrichissement
  prend plusieurs passages (`ENRICH_MAX_MINUTES`), les plus grosses positions sont traitées en premier.
- Certains déposants 13F déclarent encore en milliers après 2023 : corrigé par le prix implicite médian.
- Ne pas usurper un User-Agent de navigateur pour contourner une limitation de débit.
- `seed_demo.py` écrit des cours simulés : ne jamais le lancer sur une base réelle (ou `--purge` ensuite).
- Les services api et auth ont tous deux un package `app` : dans un même venv, le test d'intégration charge
  auth par chemin de fichier.
