# CLAUDE.md

This file provides guidance to Claude Code (claude.ai/code) when working with code in this repository.

## Fortuna

Fortuna collecte les **déclarations officielles** d'achats/ventes d'actions et de portefeuilles de personnes
influentes (élus, investisseurs, dirigeants) aux **États-Unis, Canada, Royaume-Uni, France, Allemagne, Espagne
et Italie**, les stocke dans **PostgreSQL**, calcule portefeuilles / valorisation / performance / flux, et les
affiche dans une app web (profils avec photo et camembert, activité achats/ventes, historique, secteurs,
recherche par nom ou par action, comptes utilisateurs avec devise et langue, offre **Gratuit / Pro / Business**).

Langue du projet : **français** (commentaires, messages de log). Code et identifiants en anglais.
Interface bilingue **FR / EN** (`services/frontend/src/i18n.ts`).

## Architecture (docker compose)

```
gateway (nginx + React build)  :8080   /api/* -> api:8000   /auth/* -> auth:8001   /* -> SPA
api            services/api        FastAPI, lecture seule (profils, positions, secteurs, recherche, détenteurs) + limites
                                   du plan (JWT ou X-API-Key sk_live_ + quotas), export CSV / massif, surperformance, Insiders
auth           services/auth       FastAPI, comptes (argon2 + JWT HS256), réglages, suivis, plan + facturation Stripe, alertes, clés API
collector-us   services/collector  SOURCES=us_house,us_senate,us_oge   (STOCK Act, OGE 278-T : Président, ministres)
collector-sec  services/collector  SOURCES=sec_13f,sec_form4            (SEC EDGAR)
collector-eu   services/collector  SOURCES=fr_hatvp,fr_amf,uk_parliament,de_bafin,es_cnmv
market         services/market     OpenFIGI (CUSIP/ISIN), secteurs SEC, cours Yahoo/Stooq, change BCE, splits,
                                   calcul, indices de référence, photos (job à part), envoi des alertes
migrate        image market        applique db/migrations/*.sql puis s'arrête
postgres       postgres:16
common         services/common     package partagé fortuna_common (config, DB, HTTP rate-limité, store)
frontend       services/frontend   React 18 + Vite + TS + Recharts (servi par gateway)
```

Plan détaillé (diagrammes services, JWT / clés API, barrières Gratuit/Pro/Business, Stripe, flux) : `docs/ARCHITECTURE.md`.

Les services ne s'appellent pas entre eux : ils communiquent **par la base**. `market` surveille
`ingest_runs` (toutes les `WATCH_MINUTES`) et recalcule dès qu'un collecteur a inséré des lignes.

### Flux de données
1. Collecteur : télécharge la source officielle → parse → `persons`/`person_identifiers`,
   `securities`, `transactions` (opérations) ou `holdings` (photos de portefeuille). Idempotent :
   `ingested_documents` (doc déjà traité) + contraintes `UNIQUE(source, source_ref[, line_no])`.
2. `market` (`python -m market pipeline`) : taux de change officiels **BCE** (Yahoo en secours), CUSIP→ticker
   et ISIN→ticker local (OpenFIGI, code de place par pays `jobs.EXCH`), rapprochement **par nom** des
   déclarations sans identifiant (OGE, registre britannique) avec l'index des tickers SEC (`normalize_issuer`,
   exact et non ambigu uniquement), secteur (SIC SEC → `fortuna_common/sectors.py`), cours/splits/devise
   (Yahoo, secours Stooq), puis calcul, puis photos (`market/photos.py`). Après une collecte : **recalcul ciblé**
   immédiat des personnes touchées (`persons_changed_since_last_compute`, `compute_all(ids)`), enrichissement court
   (`ENRICH_FIRST_MINUTES`) + cours des titres jamais cotés (`refresh_prices(only_new=True)`), nouveau recalcul ciblé,
   puis le passage complet. Cours téléchargés en parallèle (`jobs._parallel`, `PRICE_WORKERS`=4) ; le débit par hôte
   reste garanti par `RateLimitedClient` (créneau réservé sous verrou, attente hors verrou). Écritures groupées
   (executemany) et cours chargés par `array_agg` : calcul ~3x plus rapide.
3. `market/analytics.py` (fonctions pures) → `positions` + `person_stats` (valorisation, performance ET flux :
   `n_buys`, `n_sells`, `buy_volume_usd`, `sell_volume_usd`, `profile_kind` = portfolio | activity | empty).
   Tout est converti en **USD** ; le frontend convertit dans la devise de l'utilisateur via `/api/fx`
   (`useSession().money(v, {from})` accepte n'importe quelle devise d'origine).

### Règles de calcul (market/analytics.py)
- **holdings** (sec_13f, fr_hatvp, uk_parliament) : la dernière photo fait foi ; coût moyen reconstitué de photo en photo
  (prix implicite = valeur/quantité) ; titre absent d'une photo = position soldée. HATVP sans quantité :
  coût = valeur déclarée, valeur actuelle indexée sur le cours.
- Registre britannique : seules les participations > 70 000 £ (ou > 15 % du capital) sont déclarées, sans
  montant → valeur plancher 70 000 £ (`positions.is_floor`, affichée « ≥ »).
- **transactions** (us_house, us_senate, us_oge, sec_form4, fr_amf, de_bafin, es_cnmv) : rejeu chronologique au
  coût moyen pondéré ;
  quantité STOCK Act = milieu de fourchette ÷ cours du jour ; Form 4 : `shares_after` fait foi.
- Quantités ramenées à la base actuelle via `splits`. La photo prime sur les transactions pour un même titre.
- **Performance par période** (`period_returns`) : `person_stats.perf_1m/perf_1y/perf_3y/perf_5y` (3 ans : 011) = portefeuille
  actuel à poids d'aujourd'hui, cours d'il y a 1 mois / 1 an / 3 ans / 5 ans → dernier cours (devise de cotation) ; `None` si < 50 % de la valeur
  a un historique (`perf_coverage_pct` = couverture 1 an). Historique 5 ans rattrapé une fois par titre détenu
  (`jobs.backfill_prices`, `securities.price_backfill_at`). Tri `GET /persons?sort=perf_1m|perf_1y|perf_3y|perf_5y`.
- **Courbe de performance ajustée au délai** (`fortuna_common/replay.py`, `GET /persons/{slug}/performance`) : rejeu jour
  par jour des déclarations (opérations en variation, Form 4 `shares_after` = détention, photos 13F/HATVP = portefeuille
  complet, planchers britanniques exclus), rendement pondéré dans le temps base 100, cours x dernier taux de change.
  `portfolio` = **sans délai** (exécution à `tx_date` / `as_of_date`), `delayed` = **ajusté au délai** (exécution à
  `filed_date` ; le copieur reste en liquidités d'ici là, `cash_from`) ; `delay_gap_pts` = écart en points,
  `median_delay_days`. Indice recalé au premier jour investi (`started`). Axe = séances de l'indice ∪ des titres.
- Ligne sans cours à la date de l'opération : premier cours connu (`PriceBook.first_usd`) ; titre sans aucun cours :
  valorisé au montant déclaré net achats − ventes (`basis = declared`, coût inconnu → exclu de la performance).
- Profil `activity` dont le portefeuille reconstitué est valorisé (Trump, Pelosi) : KPI de valorisation/performance
  (« Valorisation estimée ») + flux dans la carte d'activité. Pipeline : calcul juste après les cours récents, puis
  rattrapage 5 ans et recalcul ; cours prioritaires pour les titres les plus déclarés.
- **Achat réel** (009) : `transactions.open_market` est une colonne **calculée en base** (achat/vente au marché libre :
  Form 4 codes P/S, BaFin/CNMV hors souscription, AMF hors souscription / hors plateforme / hors actions (015), élus toujours) et exclut `is_planned` (plan 10b5-1 lu par
  `sec_form4.planned_flags` : case `aff10b5One` + notes citant 10b5-1 ; case seule = tout le formulaire). Filtre
  `real` sur `/persons/{slug}/transactions` et `/transactions/recent` (`REAL_BUY` = achat au marché), `/insiders`
  (`real=true` par défaut), alertes `only_open_market`. UI : onglet « Achats réels », mentions `<TxFlags>` (« Plan 10b5-1 »,
  « Rémunération »). Les Form 4 antérieurs à avril 2023 n'ont pas la case : considérés non programmés.
- **Score de convergence** (`market/convergence.py`, table `convergence_scores`, 010) : achats au marché libre sur 30 jours
  (`CONVERGENCE_WINDOW_DAYS`) par titre ; élu +2, dirigeant de l'émetteur (Form 4 / BaFin / CNMV / AMF) +3, autre initié
  (proche, holding) +1, fonds 13F (ligne nouvelle ou renforcée, date de dépôt) +1, bonus +2 si ≥ 2 familles ; vente nette
  au marché dans la fenêtre = score 0 (`cancelled`). Pondérations `CONVERGENCE_WEIGHTS` (JSON). Niveaux : forte ≥ 7
  (élu + dirigeant), moyenne ≥ 5, faible ≥ 3. Recalculé par le pipeline (après le recalcul ciblé et le calcul complet).
  API : `GET /convergence` (Pro), `convergence` dans `/securities/{symbol}` (gratuit : `{"locked": true}`, score jamais
  envoyé) ; alertes `min_convergence`. UI : `<ConvergenceChip>`, carte en tête de la vue Insiders.
- **Badge PEA\*** (`fortuna_common/pea.py::pea_eligible`) : action dont l'ISIN commence par un code pays UE / EEE (FR, DE,
  ES, IT…, hors fonds/ETF repérés par le nom) = éligible **à titre indicatif** ; exceptions dans `pea_exceptions.yaml`
  (`include` / `exclude` par ISIN). `pea_eligible` sur positions, opérations et `/securities/{symbol}` : **Pro seulement**
  (`None` pour le gratuit). UI : `<PeaBadge>` « PEA* » + note « à vérifier auprès de votre courtier ».
- **Commissions du Congrès** (`market/committees.py`, migration 012) : jeu public unitedstates/congress-legislators
  (`unitedstates.github.io/congress-legislators/*.yaml`), élus du STOCK Act rapprochés par nom + État + chambre
  (`photos.match_member`), commissions plénières seulement → `committees` + `person_committees` ; secteurs régulés et
  libellés FR/EN dans `market/committee_sectors.yaml` (**valeurs à virgule entre guillemets**, sinon YAML coupe ; les
  commissions générales — crédits, budget, règlement — n'ont aucun secteur). Job `committees_job` au démarrage puis toutes
  les `COMMITTEES_EVERY_HOURS`=168, `python -m market committees`. API : `committees` sur `/persons/{slug}`,
  `committee_fr/committee_en` sur les opérations BUY/SELL dont le secteur est régulé (`COMMITTEE_JOIN`) ; alertes
  `only_committee`. UI : tags « Commissions » du profil, mention ⚖ « Commission » dans `<TxFlags>` (profil et fil).
- **Montant estimé** : opération sans montant ni prix (Form 4 exercice/don/attribution, ventes sans prix) →
  quantité × cours de clôture du jour (`amount_est` + `est_currency` dans les listes d'opérations, affiché « ≈ » par
  `<Amount>`) ; le même repli est dans `TX_USD` (volumes, mensuel, secteurs, Insiders).

### Offre Gratuit / Pro / Business (`fortuna_common/access.py`, `fortuna_common/billing.py`, migration 013)
- Plan dans `users.plan` (free | pro | business) ; `Viewer.pro` = pro **ou** business, `Viewer.business`. L'API identifie le
  visiteur par `Authorization: Bearer` (même `JWT_SECRET` que auth) ou `X-API-Key: sk_live_…` (empreinte SHA-256 dans
  `api_keys`, **Business seulement** : la clé d'un compte redescendu = visiteur anonyme) ; anonyme ou jeton invalide = gratuit.
- **Gratuit** : **Top 10 des personnalités** (`FREE_PROFILES`, `FREE_TOP_SQL` : `persons.free_pinned` d'abord, puis les plus
  suivies, puis valeur + flux) ; les autres fiches sont listées avec `locked: true` (🔒) et leur détail (`positions`,
  `transactions`, `activity`, `sectors`, `unlisted`, `performance`) répond **402 `profile_locked`** (`check_profile`) ;
  `/persons/{slug}` renvoie l'identité et les compteurs, valorisation et performances à `null`. Dans le Top 10 :
  opérations des `FREE_HISTORY_DAYS`=30 derniers jours seulement (`history_cutoff` : les plus anciennes
  ne sont **jamais envoyées**, seulement leur nombre `locked` → lignes floutées factices côté UI), `FREE_POSITIONS`=10
  lignes de portefeuille (reste agrégé `locked_value_usd`), dernière photo 13F/HATVP seulement. Agrégats (KPI de flux,
  graphique mensuel, secteurs) visibles. Courbe de performance : rendement brut **1 an** sans indice ni
  mode ajusté (`locked: true`, ces champs ne sont jamais envoyés ; 3 / 5 ans → 402).
- **Pro** (sinon HTTP 402 `{"code": "pro_required"}`) : historique complet, `/persons/{slug}/export.csv`
  (`kind=positions|transactions`, cellules neutralisées contre l'injection de formules), `/persons/{slug}/performance`
  sur 1 / 3 / 5 ans (déclarations rejouées, sans délai par défaut + bascule « Ajusté au délai »), indice : S&P 500 /
  CAC 40 en tête, défaut selon le pays de la personne (`DEFAULT_BENCH`), source : indice `benchmark_prices` (tâche `benchmarks_job` au démarrage puis toutes les 6 h, indépendante du pipeline),
  sinon ETF qui le réplique (`BENCHMARK_ETFS`, SPY…), sinon message « indice pas encore chargé » (`benchmark_source`) ;
  simulateur **Copy-Portfolio** `POST /copy/simulate` (page `/copier`, bouton « Copier » du profil) : sans état,
  `fortuna_common/copytrade.py::allocate` = actions entières (arrondi inférieur puis reliquat aux lignes les plus en
  retard), ligne trop chère écartée et poids réparti, rééquilibrage depuis la détention saisie (« AAPL 10 », hors cible
  = vendu), devise de l'utilisateur ; source = portefeuille d'une personne ou panier `GET /copy/baskets` (`BASKETS` :
  top 5 sénateurs / représentants US, dirigeants US / européens qui achètent sur 90 j, convergence ≥ 5) ;
  `/insiders` (Form 4 / BaFin / CNMV / AMF par secteur + consensus = ≥ 2 dirigeants acheteurs sans vente nette),
  **radar France** `GET /insiders/radar?index=cac40|sbf120&days=&real=` (page `/radar`, onglet de la vue Insiders) :
  déclarations AMF agrégées par émetteur (acheteurs, achats, ventes, net, `holding_buy_usd` = achats via une holding /
  un proche, `consensus` = ≥ 2 acheteurs et net positif), derniers achats avec « via … », bascule € / $ (= réglage de
  devise global) ; composition **indicative** des indices dans `fortuna_common/fr_indices.yaml` (`fr_indices.classify`,
  débuts de raison sociale en mots entiers, alias le plus long d'abord), panier du simulateur `fr-cac40` (« Insiders CAC 40 »),
  alertes `/auth/alerts` (e-mail Resend ou SMTP, webhook Discord restreint à discord.com + test, SMS Twilio ; envoi par
  `market/alerts.py` toutes les `ALERTS_EVERY_MINUTES`, plans pro et business) ; Pro : **3 webhooks Discord distincts**
  au plus (409 `webhook_limit`), Business illimité.
- **Business** (sinon 402 `business_required`, `require_business` dans api et auth) : tout Pro + console développeur
  `/auth/api-keys` (clé `sk_live_…` montrée une fois, 5 actives, `month_requests` par clé, `GET /auth/api-usage`),
  quotas **par compte** `API_MONTHLY_QUOTA`=100 000 / mois et `API_PER_MINUTE`=60 (compteurs en base `api_usage` /
  `api_usage_minute`, `access.count_api_call`, HTTP 429 `quota_exceeded` / `rate_limited` + `Retry-After`, en-têtes
  `X-RateLimit-*`), export massif `GET /export/bulk.csv?kind=persons|positions|transactions[&since=&country=]`
  (500 000 lignes max, en-tête `X-Rows`), **marque blanche** (`/auth/branding`, table `user_branding`) : nom affiché sur
  Discord (`username`) et sur les cartes PNG, bot Telegram de l'abonné (jeton jamais renvoyé, seulement `telegram_token_hint` ;
  `""` garde le jeton, `"-"` le retire ; `POST /auth/branding/test-telegram`), alertes `by_telegram` (402 sinon).
- Tarifs (`pages/Pricing.tsx::PRO_PRICE_EUR`, `BUSINESS_PRICE_EUR`) : Pro **10 € / mois sans engagement ou 100 € / an**,
  Business **149 € / mois**, affichés en euros (devise de facturation) avec l'équivalent indicatif dans la devise de l'utilisateur.
- `BILLING_MODE=simulation` (défaut) : `POST /auth/billing/checkout` et `PUT /auth/plan` appliquent tout de suite un palier
  **supérieur** ; un abonné ne redescend pas lui-même (HTTP 409 `downgrade_not_allowed`, badge « ★ Pro / Business » à la
  place du sélecteur), seul le compte de démo `admin` choisit librement Gratuit / Pro / Biz (sélecteur de l'en-tête).
- **Stripe prêt** (`BILLING_MODE=stripe` + `STRIPE_SECRET_KEY`, `STRIPE_WEBHOOK_SECRET`, `STRIPE_PRICE_PRO_MONTHLY`,
  `STRIPE_PRICE_PRO_YEARLY`, `STRIPE_PRICE_BUSINESS_MONTHLY`, `PUBLIC_URL`) : checkout → URL Stripe Checkout
  (`client_reference_id` = id utilisateur), `POST /auth/billing/portal` → portail client ; **webhook**
  `POST /auth/billing/webhook` = seule source de vérité de `users.plan` : signature `Stripe-Signature` vérifiée (HMAC,
  300 s), idempotent (`billing_events`), `checkout.session.completed` (abonnement relu chez Stripe),
  `customer.subscription.created|updated|deleted` (statut actif/trialing/past_due + prix connu → palier, sinon gratuit) ;
  `stripe_customer_id`, `billing_interval`, `plan_until` dans `users`. Appels Stripe en httpx (pas de SDK).
- Compte de démo `admin` / `admin` (Pro, `is_admin`) créé au démarrage d'auth si `DEMO_ADMIN=true` (défaut du
  compose), remis en Pro à chaque connexion s'il était repassé en gratuit : **`DEMO_ADMIN=false` en production**. La connexion accepte l'e-mail ou l'identifiant (`users.username`).

### Boîte d'envoi, récap hebdomadaire, cartes (migration 014)
- **Boîte d'envoi** (`fortuna_common/outbox.py::deliver`, table `outbox`) : tout message sortant (alerte, récap,
  confirmation, test) y est journalisé `sent` / `failed`, ou gardé `outbox` quand aucun fournisseur n'est configuré et
  que `DEMO_OUTBOX=true` (défaut) ; purge à 30 jours. Page admin `/boite-envoi` (`GET /auth/admin/outbox`, HTML de l'e-mail
  servi en iframe sandbox avec CSP, carte PNG jointe). Avec une clé, tout part pour de vrai sans changer le code.
- **E-mail** (`notify.send_email`) : Resend si `RESEND_API_KEY` (expéditeur `EMAIL_FROM`), sinon SMTP (`SMTP_*`), sinon
  `NotConfigured`. **Telegram** : `sendPhoto` / `sendMessage` avec le bot de l'abonné (jeton exclu des erreurs).
  **Discord** : multipart `payload_json` + `files[0]` (carte), `username` = marque.
- **Cartes PNG** (`fortuna_common/cards.py::render_card`, Pillow, 1200 × 630) : polices Inter / Fraunces embarquées
  (`fortuna_common/fonts/`, OFL ; la police par défaut de Pillow n'a pas les accents), triangles achat / vente dessinés,
  mise en page dense au-delà de 4 lignes, montants `compact` (arrondi commercial).
- **Le Récap des Insiders** (`market/digest.py`) : semaine précédente lundi → dimanche par date de **publication**
  (`COALESCE(filed_date, tx_date)`), top 5 des achats au marché libre (`TX_USD`), chiffres de la semaine, secteur le plus
  acheté, convergences ≥ 5 ; gabarits FR / EN **sans texte généré** (HTML échappé + texte brut + carte). Un numéro par
  semaine (`digest_issues`), `last_sent_week` par abonné ; job horaire, envoi dans les 48 h après lundi `DIGEST_HOUR`=7 h
  (`DIGEST_TZ`=Europe/Paris), `python -m market digest [--force]`. Abonnement gratuit (`/auth/digest/*`) : connecté = un
  clic, anonyme = double opt-in par e-mail ; désinscription en un clic (GET + POST, `List-Unsubscribe` RFC 8058). Public :
  `GET /api/digest/latest`, `/api/digest/issues`, `/api/digest/{week}/card.png` ; page `/recap`, carte sur l'accueil et
  dans les réglages, lien en pied de page.
- Fragments SQL partagés (`fx`, `TX_USD`, `EST_AMOUNT`…) : `fortuna_common/sqlfrag.py` (api + digest).

## Sources (gratuites, publiques, officielles)

| Source | Connecteur | Données | Remarques |
|---|---|---|---|
| House Clerk (STOCK Act) | `us_house` | PTR, index annuel `{YEAR}FD.zip` + PDF | PDF électroniques seulement (DocID `2…`), scans ignorés |
| Senate eFD (STOCK Act) | `us_senate` | PTR HTML | acceptation CGU + CSRF ; rapports papier ignorés |
| SEC EDGAR 13F-HR | `sec_13f` | portefeuilles trimestriels | `<value>` en milliers avant le 2023-01-03 ; options/obligations exclues |
| SEC EDGAR Form 4 | `sec_form4` | opérations d'initiés | XML brut = `primaryDocument` sans préfixe `xslF345X0n/` |
| HATVP open data | `fr_hatvp` | participations financières (DI) | photos, pas de transactions ; rapprochement nom→ticker via `companies_eu.yaml` |
| AMF BDIF | `fr_amf` | déclarations dirigeants (art. 19 MAR) | API JSON du site BDIF : `back/api/v1/informations?TypesInformation=DD&DateDebut=&DateFin=&From=&Size=100` (≤ 10 000 résultats par requête → découpage par mois), PDF `back/api/v1/documents/{path}` ; **émetteurs du SBF 120 seulement** (`AMF_INDEX`, filtre sur `societes[].raisonSociale` avant téléchargement), `AMF_DAYS`=365 au premier passage (~2 000 PDF/an, 2 req/s) ; partie française du PDF seule (copie anglaise coupée), dates « 02 décembre 2026 », ISIN d'en-tête, « X personne morale liée à Y, fonction » → personne = Y, `raw.linked` = X ; actions gratuites / de performance et case « liée à des options » → GRANT / EXERCISE ; déclaration rectificative (« annule et remplace ») → anciennes lignes supprimées ; `filed_date` = date de mise en ligne |
| OGE (US) | `us_oge` | 278-T du Président, VP, ministres… | API JSON `extapps2.oge.gov/201/Presiden.nsf/API.xsp/v3/rest` + PDF ; **scans OCR** (Trump) : parseur tolérant (dates « 9/1812026 », « salo »), montants rattachés aux fourchettes officielles |
| UK Parliament | `uk_parliament` | registre des intérêts (Shareholdings) | `interests-api.parliament.uk`, pages de **20 max** quel que soit `Take` ; photos officielles `members-api…/Thumbnail` |
| BaFin (DE) | `de_bafin` | Directors' Dealings (art. 19 MAR) | export CSV par initiale d'émetteur (cookie de session), ~1 an d'historique ; prix moyen + volume agrégé ; **émetteurs DAX 40 seulement** (`BAFIN_DAX_ONLY`), puis `jobs.curate_germany` garde les `DE_MAX_PROFILES`=10 profils les plus marquants (profil écarté mémorisé `curated:<nom>` dans `ingested_documents` : seules ses opérations postérieures le font revenir) |
| CNMV (ES) | `es_cnmv` | notifications dirigeants (art. 19 MAR) | liste `Directivos-Resultado.aspx?fechad=…&fechah=…&page=n` puis PDF « Standard Form » ; **émetteurs IBEX 35 seulement** (`CNMV_IBEX_ONLY`), puis `jobs.curate_spain` garde les `ES_MAX_PROFILES`=20 profils les plus marquants (`python -m market curate` = Espagne + Allemagne, `jobs.curate_country`) |

- Investisseurs/dirigeants suivis : `services/collector/collector/registry.yaml` (`cik` connu ou
  `edgar_name` résolu via la recherche EDGAR ; entrée ignorée si introuvable). Les élus sont découverts
  automatiquement.
- Canada / Italie : pas d'API officielle gratuite pour les élus (Commissaire à l'éthique, Camera/Senato = PDF)
  ni pour SEDI / CONSOB internal dealing → couverts via les gestionnaires qui déposent des 13F à la SEC.
- Royaume-Uni : pas de source gratuite pour les dirigeants (RNS payant). Allemagne / Espagne : les déclarations
  de patrimoine des élus (Bundestag, Congreso) ne sont pas exploitables (PDF/HTML sans actions cotées) → on
  couvre les dirigeants via BaFin et CNMV.
- Photos : job planifié **à part du pipeline** (`photos_job`, au démarrage puis toutes les `PHOTOS_EVERY_MINUTES`)
  pour qu'elles arrivent sans attendre l'enrichissement/les cours. Source officielle si disponible (UK Parliament, HATVP → Assemblée/Sénat, Congrès US via les listes
  officielles Clerk/Senate + `bioguide.congress.gov/photo/{id}.jpg`), sinon portrait Wikidata P18 (Wikimedia Commons), validé
  par catégorie/pays (`photos.pick_entity`) ; personnes morales (`persons.is_entity`) sans photo. Les images
  sont téléchargées une fois, recadrées en vignette carrée 320 px (Pillow), stockées (`photos.cache_photos`, table
  `person_photos`) ; un lien mort (404) est oublié pour laisser Wikidata prendre le relais et servies par l'API
  (`/api/persons/{slug}/photo`) : le navigateur ne charge jamais l'hôte d'origine ; sans portrait public (beaucoup de dirigeants BaFin/CNMV) : avatar
  à initiales, ou photo fournie dont on détient les droits (`python -m market photos DIR`, `photo_source=manual`) ; `photo_url` exposé par
  l'API = cette route **versionnée** (`?v=<date de cache>`, cache immuable 1 an + ETag, mise en cache par nginx) ;
  `&s=sm` = vignette 96 px (`person_photos.data_sm`, ~3 Ko) pour les petits avatars, 320 px pour le profil.
- Photo de profil des **utilisateurs** : `PUT /auth/me/avatar` (corps = image, 5 Mo max, nginx `client_max_body_size`),
  ré-encodée en JPEG 256 px (métadonnées supprimées), table `user_avatars`, servie par clé aléatoire `/auth/avatars/{key}.jpg`.
- SEC : `SEC_USER_AGENT` obligatoire ("Nom email"), ≤ 10 req/s (limites dans `fortuna_common/http.py`).

## État du projet (décembre 2026)

Livré, dans l'ordre des commits :
1. **v1** : collecteurs US (House, Senate, 13F, Form 4) + FR (HATVP), calcul, API, React.
2. **v2** : Royaume-Uni, BaFin, CNMV, OGE (Trump), devises par utilisateur, profils d'activité, photos, interface FR/EN.
3. **Photos** : portraits officiels puis Wikidata, cache en base, import manuel, reprise sur 429.
4. **Free / Pro** : limites côté serveur, export CSV, alertes, clés API, surperformance, Insiders.
5. **Performance 1 mois / 1 an / 5 ans** triable, montants estimés « ≈ », plan d'architecture (`docs/ARCHITECTURE.md`).
6. **Identité visuelle** : logo « fortuna. », drapeaux SVG, traduction sans décalage, tarifs 5 €/mois ou 30 €/an.
7. **Skills** `grill-me` et `grilling` (mattpocock/skills, MIT, copie à l'identique dans `.claude/skills/`).
8. **Lot précédent** :
   - courbe portefeuille vs indice (tâche indices dédiée + ETF de secours) ;
   - un abonné Pro ne repasse pas en gratuit ;
   - photo de profil utilisateur ;
   - vignettes 96 px + cache ;
   - valorisation des profils d'activité (Trump, Pelosi) ;
   - Espagne limitée à 20 profils IBEX 35.
9. **v3** (branche `claude/fortuna-v3`, 11 lots) : photos et portefeuilles plus rapides ; 10 profils DAX 40 ; filtre
   « achat réel » + plans 10b5-1 ; score de convergence ; badge PEA* ; performance 3 ans, S&P 500 / CAC 40 et mode
   « ajusté au délai » ; simulateur Copy-Portfolio et paniers ; commissions du Congrès ; trois paliers Gratuit / Pro /
   Business, Top 10 gratuit, Stripe prêt, clés `sk_live_` et quotas ; boîte d'envoi de démo, « Le Récap des Insiders »,
   marque blanche Discord / Telegram et cartes PNG ; connecteur AMF réactivé (BDIF) et radar CAC 40 / SBF 120.

Migrations appliquées :

| Fichier | Contenu |
|---|---|
| 001_schema | schéma de base |
| 002_market | cours, change, splits, positions |
| 003_europe_activity_i18n | pays GB/DE/ES, flux, langue |
| 004_floor_values | valeurs plancher britanniques |
| 005_person_photos | photos des personnalités |
| 006_plans_alerts_api | plan, alertes, clés API, indices |
| 007_period_perf | perf 1m/1a/5a, `price_backfill_at` |
| 008_user_avatars | photos des utilisateurs, `data_sm` |
| 009_open_market | `is_planned`, `open_market` (calculée), alertes `only_open_market` |
| 010_convergence | `convergence_scores`, alertes `min_convergence` |
| 011_perf_3y | `person_stats.perf_3y` |
| 012_committees | `committees`, `person_committees`, alertes `only_committee` |
| 013_tiers_billing | palier `business`, colonnes Stripe, `billing_events`, `persons.free_pinned`, `api_usage(_minute)` |
| 014_outbox_digest_whitelabel | `outbox`, `digest_subscribers`, `digest_issues`, `user_branding`, alertes `by_telegram` |
| 015_amf_radar | `open_market` AMF hors plateforme et hors actions exclus, index émetteur AMF |

La prochaine migration est la 016.

État des tests : 63 tests unitaires (collector + market) et 31 tests d'intégration, tous verts.

Pistes ouvertes (non faites) :
- vrai paiement : Stripe est prêt, il reste à créer les produits / prix et à renseigner les clés (`BILLING_MODE=stripe`) ;
- fournisseur de cours compatible datacenter ;
- Canada / Italie : élus non couverts (pas de source gratuite).

## Façon de travailler sur ce dépôt

- **Langue** :
  - réponses et rapports à l'utilisateur en **français** ;
  - messages de commit en français, à l'infinitif ou au nominal (« Logo « fortuna. », drapeaux SVG… ») ;
  - aucun identifiant de modèle dans le code ni dans les commits.
- **Git** :
  - ne jamais committer `.env` ;
  - pas de pull request sans demande explicite ;
  - pousser uniquement sur la branche de travail indiquée par la session.
- **Avant de livrer** :
  - lancer les tests unitaires et d'intégration, puis `npm run typecheck` ;
  - vérifier l'interface dans un vrai navigateur (Playwright est préinstallé), en FR et en EN, à 1360 / 1024 / 390 px, sans décalage au changement de langue ;
  - mettre à jour ce fichier et `docs/ARCHITECTURE.md`.
- **Comptes de test** :
  - `admin` / `admin` = démo Pro, sélecteur Gratuit / Pro / Biz libre (le revoir en Pro après les captures) ;
  - visiteur déconnecté = gratuit ;
  - un compte gratuit créé par l'inscription.
- **Conteneur cloud sans accès direct au réseau Docker** : construire les images avec `docker build --network host`, puis `docker compose up -d --no-deps <service>`. Si `dockerd` s'arrête, le relancer puis faire `docker compose start`.
- **Pour cuisiner l'utilisateur sur un plan** : skill `grilling` (ou `/grill-me`).

## Commandes

```bash
cp .env.example .env && sed -i "s/^JWT_SECRET=.*/JWT_SECRET=$(openssl rand -hex 32)/" .env
docker compose up -d --build                     # stack complète -> http://localhost:8080
docker compose run --rm collector-sec python -m collector run sec_13f   # collecte immédiate
docker compose run --rm market python -m market pipeline                 # enrichir + cours + calcul
docker compose run --rm market python -m market analytics                # recalcul seul
docker compose run --rm -v ./photos:/photos market python -m market photos /photos   # photos fournies (<slug>.jpg)
docker compose logs -f collector-us market
```

Développement local (Python ≥ 3.12, Node 22) :

```bash
python -m venv .venv && . .venv/bin/activate
pip install -e services/common -e "services/collector[test]" -e "services/market[test]" -e "services/api[test]" -e "services/auth[test]"
pytest services/collector services/market        # tests unitaires (parseurs, calcul) — sans DB
docker compose up -d postgres && pytest tests/integration   # bout en bout sur la base fortuna_test
python scripts/seed_demo.py [--purge]             # données FICTIVES pour travailler l'UI hors réseau (+ scénario récent RECENT)
cd services/frontend && npm install && npm run dev   # Vite :5173, proxy /api /auth -> :8080
npm run typecheck                                 # pas de linter configuré (ni ruff ni eslint)
npm run build                                     # tsc -b && vite build
```

Un seul test (pas de pytest.ini : passer le chemin du fichier) :

```bash
pytest services/market/tests/test_analytics.py -k period_returns
pytest tests/integration/test_pipeline.py::test_<nom> -x   # nécessite postgres (base fortuna_test)
```

## Conventions

- **Nouvelle source** : `services/collector/collector/connectors/<pays>_<source>.py`, classe `Connector`
  avec `name`, `description`, `run() -> int`. Séparer **parseur pur** (testé sur fixture dans
  `services/collector/tests/fixtures/`) et téléchargement. Écrire via `fortuna_common.store`
  (`upsert_person`, `insert_transaction`, `insert_holding`, `mark_ingested`). L'enregistrer dans
  `collector/__main__.py::CONNECTORS` et dans `SOURCES` du compose. Ajouter son libellé dans
  `api/app/main.py::SOURCES` et `frontend/src/format.ts::SOURCE_LABEL`.
- **Schéma** : uniquement par nouveau fichier `db/migrations/NNN_nom.sql` idempotent (jamais modifier un
  fichier déjà appliqué). `persons.category` ∈ politician/investor/executive, `country` ∈ US/CA/GB/FR/DE/ES/IT (003),
  `tx_type` ∈ BUY/SELL/EXCHANGE/GRANT/EXERCISE/GIFT/OTHER.
- SQL : SQLAlchemy Core + `text()` avec paramètres nommés, jamais de f-string avec des valeurs utilisateur
  (les f-strings ne servent qu'à assembler des fragments constants).
- Un document en erreur ne doit pas bloquer une collecte : `mark_ingested(..., "error", détail)` et continuer.
- `market_symbol` = symbole Yahoo (`BRK-B`, `MC.PA`, `ENI.MI`, `RY.TO`) via `store.market_symbol_for`.
- Frontend : appels uniquement via `src/api.ts` ; tout montant passe par `useSession().money(v, {from, compact})`
  (conversion vers la devise de l'utilisateur, jamais d'affichage en devise d'origine) ; textes via
  `useSession().t("clé")` (clés dans `i18n.ts`, FR et EN obligatoires — le typage l'impose) ; secteurs, rôles et
  organisations produits en français côté serveur sont traduits à l'affichage (`sectorLabel`, `roleLabel`,
  `orgLabel`). **Pas de décalage au changement de langue** : libellés de l'en-tête, boutons, filtres, onglets, badges via
  `<Tw k="clé" />` (FR et EN superposés, la plus longue fixe la largeur ; `block` pour un paragraphe), `<Both render={(l) => …} />`
  pour un libellé calculé. Drapeaux : composant SVG `<Flag country=… />` (jamais d'emoji : Windows ne les affiche pas ;
  dans un `<option>` libellé seul). Logo : mot-symbole « fortuna. » (`Wordmark`, police Fraunces auto-hébergée).
  Profils `activity` (seulement des opérations) : KPI de flux + graphique mensuel achats/ventes. Graphiques : palette catégorielle
  `--series-1..8` dans l'ordre (validée daltonisme), au-delà de 8 → « Autres » ; type d'opération toujours
  icône + libellé, jamais la couleur seule. Thèmes clair/sombre via `data-theme` sur `<html>`.
- Fonction Pro : dépendance `require_pro` (api et auth) côté serveur, jamais un simple masquage UI ; côté UI
  `useSession().isPro`, composants `components/pro.tsx` (`LockedRows`, `ProTeaser`, `ExportMenu`, `AlertButton`,
  `PlanToggle`) ; les pages rechargent leurs données quand `plan` change.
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
- Wikimedia (Wikidata/Commons) répond 429 depuis les IP de datacenter partagées : les photos se remplissent au
  fil des passages (`PHOTOS_MAX_PER_RUN`) : candidats chargés par lots de 50 (`search_photos`), pause croissante sur 429
  avec Retry-After (`Backoff`, budget `PHOTOS_MAX_PAUSE_SECONDS`=900), profils suivis puis élus d'abord (`PRIORITY`).
- OGE : beaucoup de 278-T ne sont pas téléchargeables (« Request this Document ») ; seuls les liens PDF directs
  sont traités. Les obligations municipales (majorité des lignes de Trump) n'ont pas de ticker.
- `seed_demo.py` écrit des cours simulés : ne jamais le lancer sur une base réelle (ou `--purge` ensuite).
- Les services api et auth ont tous deux un package `app` : dans un même venv, le test d'intégration charge
  auth par chemin de fichier.
- Les indices de référence ne doivent pas dépendre de la fin du pipeline (trop long au premier passage) : `benchmarks_job`
  tourne seul. Sans indice, la courbe Pro bascule sur un ETF (`benchmark_source = "etf:SPY"`).
- Profils d'activité : le calcul doit tourner **avant** le rattrapage 5 ans des cours, sinon Trump / Pelosi restent sans
  valorisation pendant des heures.
- CSS et `<Tw>` : un sélecteur descendant (`li span`) touche aussi les deux `<span>` internes de `Tw` → utiliser `>`.
- Tests d'intégration auth : la limitation des tentatives est en mémoire, `mod._attempts.clear()` entre deux scénarios.
- Playwright : l'en-tête contient un champ de recherche, viser le formulaire par `main form input` ; prévoir des
  expressions FR|EN dans les sélecteurs par nom.
- Récap : le compte de démo n'a aucun numéro tant que `python -m market digest --force` n'a pas tourné ; hors fenêtre
  du lundi, le job horaire ne fait rien (normal).
- Boîte d'envoi : un test Telegram avec un faux jeton contacte quand même api.telegram.org (statut `failed`) ; pour la démo,
  laisser le jeton vide.
- Un abonné (non admin) ne redescend pas de palier par l'API : pour tester un retour au gratuit, modifier `users.plan` en base.
- Tests d'intégration : la fixture `api_free` épingle toutes les personnes (`free_pinned`) pour que le Top 10 gratuit ne
  verrouille pas les fiches de la fixture ; le verrouillage est testé à part (`test_free_top10_profiles`).
- Base de démo : 21 personnes fictives (dont 7 dirigeants français du scénario `RADAR`), 11 hors Top 10 (fiche verrouillée en gratuit).
- Playwright : chaque script se connecte (`/auth/login`) ; après une dizaine d'exécutions la limitation des tentatives
  (en mémoire) renvoie une erreur et la page s'affiche en **gratuit** → redémarrer auth avant de reprendre des captures.
- AMF : la composition CAC 40 / SBF 120 de `fr_indices.yaml` est figée à la main ; la revoir à chaque révision Euronext
  (mars, juin, septembre, décembre). Les sociétés de droit étranger (Airbus, Stellantis…) ne déclarent pas à l'AMF.
- AMF : les montants en euros restent à 0 tant que `market` n'a pas chargé les taux BCE (`refresh_fx`).
- Playwright + compte `admin` : la langue **et la devise** sont enregistrées **côté serveur** à chaque bascule FR/EN ; un script qui bascule
  doit revenir à la langue de départ, sinon la session suivante démarre dans l'autre langue.
- Docker Hub peut répondre 429 (images de base) : lancer alors api / auth en `uvicorn` (ports 8000 / 8001), une petite
  passerelle sur :8080 qui retire les préfixes `/api` et `/auth`, et `npx vite` (son proxy vise :8080).
- Migrations : le runner passe le SQL à psycopg, un `%` littéral (ex. `LIKE 'x%'`) casse l'exécution → `starts_with()`.
- `<select>` natif : sa largeur suit le libellé choisi → classe `fixed-select` pour éviter le décalage FR/EN.
