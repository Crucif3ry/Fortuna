# Architecture de Fortuna

Fortuna est un ensemble de microservices Docker. Ils ne s'appellent **jamais** entre eux en HTTP :
ils communiquent **uniquement par PostgreSQL**. Le navigateur ne connaît qu'un seul point d'entrée,
la passerelle nginx (port 8080).

## 1. Vue d'ensemble

```mermaid
flowchart LR
    subgraph Internet["Sources officielles (publiques, gratuites)"]
        SEC["SEC EDGAR<br/>13F · Form 4"]
        STOCK["House Clerk · Senate eFD<br/>(STOCK Act)"]
        OGE["OGE 278-T<br/>(Président, ministres)"]
        EU["HATVP · AMF · UK Parliament<br/>BaFin · CNMV"]
        MKT["OpenFIGI · BCE<br/>Yahoo / Stooq · Wikidata"]
    end

    Browser(["Navigateur<br/>React SPA"])
    Dev(["Script / outil tiers<br/>X-API-Key"])

    subgraph Docker["docker compose"]
        GW["gateway :8080<br/>nginx + build React"]
        API["api :8000<br/>FastAPI lecture seule"]
        AUTH["auth :8001<br/>FastAPI comptes"]
        CUS["collector-us"]
        CSEC["collector-sec"]
        CEU["collector-eu"]
        MARKET["market<br/>enrichissement · cours · calcul<br/>photos · alertes · récap"]
        MIG["migrate<br/>(one-shot)"]
        DB[("PostgreSQL 16")]
    end

    Browser -- "/ (SPA)" --> GW
    Browser -- "/api/*" --> GW
    Browser -- "/auth/*" --> GW
    Dev -- "/api/*" --> GW
    GW -- "/api/* → /*" --> API
    GW -- "/auth/* → /*" --> AUTH

    API -- "SELECT" --> DB
    AUTH -- "users, réglages,<br/>alertes, clés API" --> DB
    STOCK --> CUS
    OGE --> CUS
    SEC --> CSEC
    EU --> CEU
    CUS -- "transactions" --> DB
    CSEC -- "holdings / transactions" --> DB
    CEU -- "holdings / transactions" --> DB
    MKT --> MARKET
    MARKET <-- "ingest_runs → positions,<br/>person_stats, prices…" --> DB
    MIG -- "db/migrations/*.sql" --> DB
    MARKET -. "e-mail · Discord · SMS" .-> Notif(["Utilisateurs Pro"])
```

Version texte :

```
                         ┌──────────────── navigateur (SPA React) ───────────────┐
                         │   JWT dans localStorage → Authorization: Bearer …     │
                         └───────────────────────────┬───────────────────────────┘
                                                     │ :8080
                              ┌──────────────────────▼──────────────────────┐
  script tiers ──X-API-Key──▶ │ gateway (nginx)                              │
                              │  /api/*  ─────▶ api:8000   (préfixe retiré)  │
                              │  /auth/* ─────▶ auth:8001  (login/register   │
                              │                 limités à 10 req/min/IP)     │
                              │  /*      ─────▶ index.html (SPA)             │
                              └───────┬───────────────────────┬─────────────┘
                                      │                       │
                         ┌────────────▼───────┐    ┌──────────▼─────────┐
                         │ api (lecture seule)│    │ auth               │
                         │ vérifie JWT ou clé │    │ argon2, émet JWT   │
                         │ → plan Free/Pro    │    │ plan, alertes, clés│
                         └────────────┬───────┘    └──────────┬─────────┘
                                      │      SQL uniquement   │
  ┌─────────────┐  ┌──────────────┐  ┌▼──────────────────────▼┐  ┌────────────────────────┐
  │collector-us │  │collector-sec │  │      PostgreSQL 16     │  │ market                 │
  │House·Senate │─▶│13F · Form 4  │─▶│ persons · securities   │◀▶│ BCE · OpenFIGI · cours │
  │OGE          │  │              │  │ transactions · holdings│  │ analytics → positions, │
  └─────────────┘  └──────────────┘  │ positions · person_stats│ │ person_stats (perf 1m/ │
  ┌─────────────┐                    │ users · api_keys · …   │  │ 1a/5a), photos, alertes│
  │collector-eu │───────────────────▶│ ingest_runs            │  └────────────────────────┘
  │HATVP·UK·DE·ES                    └────────────────────────┘
  └─────────────┘
```

## 2. Services

| Service | Image | Port interne | Rôle |
|---|---|---|---|
| `gateway` | nginx + build Vite | **8080** (exposé) | point d'entrée unique, sert la SPA, route `/api` et `/auth`, en-têtes de sécurité, limitation des tentatives de connexion |
| `api` | `services/api` | 8000 | API publique **en lecture seule** : profils, positions, opérations, secteurs, recherche, détenteurs, flux, change ; fonctions Pro (export CSV, surperformance, Insiders) |
| `auth` | `services/auth` | 8001 | inscription / connexion (argon2 + JWT HS256), réglages (devise, langue), suivis, plan Gratuit/Pro/Business + facturation Stripe (webhook), alertes, clés API |
| `collector-us` | `services/collector` | — | `us_house`, `us_senate`, `us_oge` (STOCK Act, 278-T) |
| `collector-sec` | `services/collector` | — | `sec_13f`, `sec_form4` (EDGAR, ≤ 10 req/s, User-Agent déclaré) |
| `collector-eu` | `services/collector` | — | `fr_hatvp`, `fr_amf` (SBF 120), `uk_parliament`, `de_bafin`, `es_cnmv` |
| `market` | `services/market` | — | ordonnanceur : change BCE, CUSIP/ISIN → ticker, secteurs, cours + rattrapage 5 ans, calcul, indices de référence, photos, envoi des alertes |
| `migrate` | image market | — | applique `db/migrations/*.sql` (idempotents) puis s'arrête ; les autres services en dépendent |
| `postgres` | postgres:16 | 5432 | unique point d'échange entre services |

## 3. Authentification : JWT et clés API

```mermaid
sequenceDiagram
    autonumber
    participant B as Navigateur
    participant G as gateway (nginx)
    participant A as auth
    participant P as api
    participant D as PostgreSQL
    participant S as Stripe

    B->>G: POST /auth/login {identifiant ou e-mail, mot de passe}
    Note over G: limit_req 10/min/IP
    G->>A: POST /login
    A->>D: SELECT users (argon2.verify)
    A-->>B: {token: JWT HS256 {sub: user_id, iat, exp}}
    Note over B: token stocké côté client

    B->>G: GET /api/persons/elon-musk/transactions<br/>Authorization: Bearer JWT
    G->>P: GET /persons/elon-musk/transactions
    Note over P: jwt.decode(JWT_SECRET partagé)<br/>→ user_id → users.plan
    P->>D: SELECT … (coupure 30 j si Free)
    P-->>B: {items, locked, history_days}

    B->>G: POST /auth/billing/checkout {plan: pro, interval: year}
    alt BILLING_MODE=simulation
        A->>D: UPDATE users SET plan='pro'
    else BILLING_MODE=stripe
        A-->>B: {url: Stripe Checkout}
        B->>S: paiement (Stripe)
        S->>G: POST /auth/billing/webhook (Stripe-Signature)
        A->>D: billing_events (idempotence) · UPDATE users SET plan, stripe_customer_id, plan_until
    end
```

Facturation (`fortuna_common/billing.py`) : appels Stripe en httpx (Checkout, portail client, relecture d'abonnement),
signature des webhooks vérifiée (HMAC-SHA256, 5 min), correspondance prix → palier par variables d'environnement
(`STRIPE_PRICE_PRO_MONTHLY`, `STRIPE_PRICE_PRO_YEARLY`, `STRIPE_PRICE_BUSINESS_MONTHLY`). Le webhook est la seule source
de vérité du plan payant ; un abonné ne redescend jamais lui-même (résiliation à l'échéance → `customer.subscription.deleted`).

- **Un seul secret partagé** `JWT_SECRET` (≥ 32 caractères) : `auth` signe, `api` vérifie. Aucun appel
  réseau entre les deux.
- **Clé API** (`X-API-Key: sk_live_…`) : créée dans la console développeur (`POST /auth/api-keys`, **Business**
  seulement, 5 actives max). Elle n'est montrée qu'une fois, puis seule son empreinte **SHA-256** est stockée
  (`api_keys.key_hash`). `api` la résout en `Viewer(plan, via="api_key", key_id)` et compte l'appel
  (`access.count_api_call` : `api_usage_minute` / `api_usage`, quotas **par compte** 60 / min et 100 000 / mois →
  HTTP 429, en-têtes `X-RateLimit-*`).
- **Visiteur** = `fortuna_common.access.resolve_viewer` : Bearer valide → plan de l'utilisateur ; clé valide, non
  révoquée et compte Business → Business ; sinon (anonyme, jeton expiré ou invalide, clé d'un compte redescendu) → **Gratuit**.

## 4. Gratuit / Pro / Business : où sont les barrières

```mermaid
flowchart TD
    R["Requête /api/*"] --> V{"resolve_viewer"}
    V -- "Bearer JWT (plan=pro)" --> PRO["Viewer pro"]
    V -- "Bearer JWT (plan=business)" --> BIZ["Viewer business"]
    V -- "X-API-Key sk_live_ (compte Business)" --> Q{"quotas<br/>60 / min · 100 000 / mois"}
    Q -- "dépassé" --> T["HTTP 429 rate_limited / quota_exceeded"]
    Q --> BIZ
    V -- "anonyme / free / jeton invalide" --> FREE["Viewer free"]
    BIZ --> PRO
    BIZ --> B2["export massif /export/bulk.csv · clés API<br/>webhooks illimités (Pro : 3)<br/>marque blanche Discord / Telegram + cartes PNG"]
    FREE --> T10["Top 10 des personnalités seulement<br/>autres fiches : locked, détail → 402 profile_locked"]

    FREE --> H["history_cutoff = aujourd'hui − 30 j<br/>lignes plus anciennes jamais envoyées,<br/>seul leur nombre <code>locked</code>"]
    FREE --> L["positions : 10 premières lignes,<br/>reste agrégé <code>locked_value_usd</code>"]
    FREE --> X["export.csv · performance 3 / 5 ans · insiders · convergence · copy<br/>→ HTTP 402 {code: pro_required}"]
    FREE --> N["pea_eligible = null, convergence = {locked}<br/>performance : 1 an brut, sans indice ni délai"]
    PRO --> ALL["historique complet, toutes les lignes,<br/>export CSV, surperformance vs indice, Insiders + radar CAC 40 / SBF 120,<br/>score de convergence, badge PEA*,<br/>courbes 1 / 3 / 5 ans sans délai ou ajustées,<br/>simulateur Copy-Portfolio"]
```

Badge PEA\* : règle indicative sur le préfixe de l'ISIN (UE / EEE, fonds exclus), exceptions dans
`fortuna_common/pea_exceptions.yaml` ; le champ `pea_eligible` n'est rempli que pour un visiteur Pro.

Simulateur Copy-Portfolio (`POST /api/copy/simulate`, Pro, sans état) : pondérations du portefeuille d'une personne ou
d'un panier (`GET /api/copy/baskets`), derniers cours convertis dans la devise demandée, puis
`fortuna_common/copytrade.py::allocate` (actions entières, reliquat, rééquilibrage depuis la détention saisie). Rien
n'est enregistré : l'utilisateur recopie les ordres chez son courtier.

Radar France (`GET /api/insiders/radar`, Pro) : déclarations AMF des dirigeants et de leurs holdings, filtrées sur la
composition indicative du CAC 40 / SBF 120 (`fortuna_common/fr_indices.yaml`), agrégées par émetteur en Python.

```mermaid
flowchart LR
    L["BDIF : listing JSON par mois<br/>(DateDebut / DateFin, 100 par page)"] --> F{"raison sociale<br/>∈ SBF 120 ?"}
    F -- "non" --> X["ignorée (PDF jamais téléchargé)"]
    F -- "oui" --> P["PDF → parse_declaration_text<br/>(partie FR, holding liée, GRANT / EXERCISE)"]
    P --> T["transactions fr_amf<br/>raw : issuer, index, linked, venue, off_market"]
    T --> OM["open_market (015) :<br/>hors souscription, hors plateforme, actions seulement"]
    OM --> R["/insiders/radar · /insiders · convergence · récap · panier fr-cac40"]
```

Côté `auth`, la même dépendance `require_pro` protège alertes et clés API. L'interface ne fait que refléter ces
réponses (lignes floutées factices, `ProTeaser`) : aucune donnée Pro n'est envoyée à un visiteur gratuit.

## 5. Flux de données

```mermaid
flowchart LR
    C["Collecteur<br/>télécharge → parse"] -->|"upsert_person · insert_transaction<br/>insert_holding · mark_ingested"| DB[(PostgreSQL)]
    C -->|"ingest_runs (n lignes)"| DB
    DB -->|"surveillé toutes les WATCH_MINUTES"| M["market pipeline"]
    M --> FX["1. change BCE (Yahoo en secours)"]
    FX --> EN["2. OpenFIGI CUSIP/ISIN → ticker,<br/>noms → index SEC, secteur SIC"]
    EN --> PR["3. cours + splits (Yahoo, Stooq),<br/>rattrapage d'historique 5 ans"]
    PR --> AN["4. analytics.py (fonctions pures)"]
    AN -->|"positions · person_stats<br/>(valeur, perf, flux, perf 1m/1a/5a)"| DB
    AN --> BM["5. indices de référence<br/>(benchmark_prices)"]
    DB --> API["api → SPA"]
```

- **Idempotence** : `ingested_documents` + `UNIQUE(source, source_ref[, line_no])` ; un document en erreur est marqué
  `error` sans bloquer la collecte.
- **Calcul** (`market/analytics.py`) : photos de portefeuille (13F, HATVP, UK) ou rejeu des opérations au coût moyen
  pondéré (STOCK Act, Form 4, AMF, BaFin, CNMV) ; tout converti en **USD**, la SPA convertit dans la devise de l'utilisateur
  (`/api/fx`).
- **Performance par période** (`period_returns`) : portefeuille actuel, poids d'aujourd'hui, rendement de chaque ligne
  entre le cours d'il y a 1 mois / 1 an / 3 ans / 5 ans et le dernier cours ; non calculée si moins de 50 % de la valeur
  a un historique. Triable : `GET /api/persons?sort=perf_1m|perf_1y|perf_3y|perf_5y`.
- **Courbe ajustée au délai** (`fortuna_common/replay.py`, à la demande dans l'API) : les déclarations sont rejouées
  deux fois, au jour de l'opération (« sans délai », rendement théorique) et au jour de leur publication légale
  (« ajusté au délai », rendement atteignable par un copieur) ; l'écart en points mesure le coût du délai de publication.

```mermaid
flowchart LR
    T["transactions<br/>tx_date · filed_date"] --> E["événements de rejeu<br/>delta · set (shares_after) · snapshot"]
    H["holdings 13F / HATVP<br/>as_of_date · filed_date"] --> E
    E -->|"date de l'opération"| S["courbe sans délai"]
    E -->|"date de publication"| D["courbe ajustée au délai"]
    B["benchmark_prices<br/>S&P 500 · CAC 40…"] --> I["indice recalé au 1er jour investi"]
    S & D & I --> API["GET /persons/{slug}/performance"]
```
- **Achat réel** : colonne calculée `transactions.open_market` (marché libre, hors attributions, exercices,
  souscriptions et plans 10b5-1 `is_planned`) ; filtre `real` des listes d'opérations, de la vue Insiders et des alertes.
- **Score de convergence** (`market/convergence.py`) : par titre, achats au marché libre de familles différentes (élus,
  dirigeants de l'émetteur, autres initiés, fonds 13F) sur 30 jours ; une vente nette l'annule. Table `convergence_scores`,
  `GET /api/convergence` (Pro), pastille floutée en gratuit.
- **Curation** (`jobs.curate_country`) : Espagne (IBEX 35, 20 profils) et Allemagne (DAX 40, 10 profils) ne gardent que
  les dirigeants les plus marquants (volume, poste, émetteur de l'indice, achats, portrait).
- **Montant estimé** : une opération sans montant ni prix (exercice, don, attribution…) est valorisée à
  quantité × cours de clôture du jour (`amount_est`, affiché « ≈ »).

## 6. Tâches planifiées de `market`

| Tâche | Fréquence | Effet |
|---|---|---|
| `pipeline` | cron (`PRICES_CRON`, 22 h 30 UTC en semaine) + dès qu'un collecteur insère (`WATCH_MINUTES`) | recalcul ciblé des personnes touchées, change, enrichissement court (`ENRICH_FIRST_MINUTES`), cours des titres jamais cotés, recalcul ciblé ; puis enrichissement complet, cours (`PRICE_WORKERS` en parallèle), calcul complet, rattrapage 5 ans, indices |
| `photos_job` | démarrage puis `PHOTOS_EVERY_MINUTES` (30) | portraits officiels / Wikidata → vignette 320 px dans `person_photos`, servie par `/api/persons/{slug}/photo` (le navigateur ne contacte jamais l'hôte d'origine) ; sans portrait : initiales. Ordre : profils suivis, élus, poids ; candidats Wikidata chargés par lots de 50 ; pause croissante sur 429 (`PHOTOS_MAX_PAUSE_SECONDS`) ; portraits mis en cache par paquets de 10 au fil de l'eau |
| `alerts.dispatch` | `ALERTS_EVERY_MINUTES` (5) | nouvelles opérations des personnes suivies → e-mail (Resend ou SMTP), webhook Discord (hôte discord.com uniquement), SMS (Twilio), Telegram (bot de l'abonné, Business) ; Business : nom de marque + carte PNG ; filtres achats, marché libre, convergence, secteur de commission ; journal `alert_deliveries` ; chaque message passe par la boîte d'envoi (`outbox`) |
| `digest` | toutes les heures (envoi le lundi à `DIGEST_HOUR` h, `DIGEST_TZ`) | « Le Récap des Insiders » : top 5 des achats au marché libre de la semaine publiée, gabarits FR / EN sans texte généré + carte PNG ; un numéro par semaine (`digest_issues`), une fois par abonné confirmé (`last_sent_week`) |
| `committees_job` | démarrage puis `COMMITTEES_EVERY_HOURS` (168) | commissions du Congrès (congress-legislators) → `committees`, `person_committees` ; secteurs régulés d'après `market/committee_sectors.yaml` (badge « Commission » sur les opérations d'un élu dans un de ces secteurs) |

### Envois sortants : boîte d'envoi et cartes

```mermaid
flowchart LR
    A["alerts.dispatch / digest / auth (confirmation, tests)"] --> D["outbox.deliver"]
    D --> P{"fournisseur configuré ?"}
    P -- "oui" --> S["Resend / SMTP · Twilio · Discord · Telegram"]
    S -- "OK" --> OK["outbox : sent"]
    S -- "erreur" --> KO["outbox : failed + détail"]
    P -- "non, DEMO_OUTBOX=true" --> DEMO["outbox : outbox (démo)"]
    C["cards.render_card (Pillow, Inter / Fraunces)"] -.-> A
    DEMO --> ADM["/boite-envoi (admin)"]
    OK --> ADM
```

## 7. Sécurité, en bref

- Mots de passe **argon2** ; JWT HS256 avec expiration (`JWT_TTL_HOURS`) ; `JWT_SECRET` obligatoire.
- Tentatives de connexion limitées dans nginx (10/min/IP) et en mémoire dans `auth`.
- SQL paramétré (`text()` + paramètres nommés) ; export CSV neutralisé contre l'injection de formules.
- Webhooks restreints à `discord.com` / `discordapp.com` (pas de SSRF vers le réseau interne) ; Telegram : jeton et
  identifiant de discussion validés par expression régulière, jeton jamais renvoyé au navigateur ni écrit dans les erreurs.
- Récap : double opt-in pour les anonymes, désinscription en un clic par jeton aléatoire ; HTML des e-mails échappé,
  affiché côté admin dans une iframe `sandbox` avec CSP.
- `DEMO_ADMIN=false` et un vrai `BILLING_MODE` en production.
