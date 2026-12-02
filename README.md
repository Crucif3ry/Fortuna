# Fortuna

Qui achète quoi ? Fortuna rassemble les **déclarations boursières officielles** des élus, investisseurs et
dirigeants des **États-Unis, du Canada, du Royaume-Uni, de France, d'Allemagne, d'Espagne et d'Italie** :

- **STOCK Act** : transactions des membres du Congrès US (Chambre via House Clerk, Sénat via eFD) ;
- **OGE 278-T** : transactions du Président (Donald J. Trump), du vice-président et des ministres ;
- **UK Parliament** : participations déclarées par les députés britanniques (registre des intérêts) ;
- **BaFin** (Allemagne) et **CNMV** (Espagne) : opérations des dirigeants de sociétés cotées (règlement MAR) ;
- **SEC 13F** : portefeuilles trimestriels (Buffett, Burry, Ackman, Fairfax/Prem Watsa, Carmignac…) ;
- **SEC Form 4** : opérations des dirigeants (Musk, Bezos, Zuckerberg, Huang…) ;
- **HATVP** : participations financières déclarées par les députés, sénateurs, ministres et eurodéputés français ;
- **AMF** : déclarations des dirigeants (connecteur expérimental, désactivé par défaut).

Toutes les sources sont **gratuites, publiques et sans clé**. Les données sont stockées dans PostgreSQL puis
affichées :

- un profil par personne (avec photo) : camembert du portefeuille, valorisation totale, performance totale et par
  action, répartition sectorielle, historique des achats/ventes, déclarations de portefeuille, liens vers les
  sources ; pour les personnes qui ne déclarent que des opérations : flux d'achats/ventes par mois, titres les
  plus échangés, secteurs achetés/vendus ;
- une page par action : cours, détenteurs, transactions déclarées ;
- une recherche **par nom** ou **par action détenue** (« alphabet » → tous les détenteurs de GOOGL et GOOG) ;
- une interface en **français ou en anglais**, avec conversion de tous les montants en USD / EUR / GBP / CAD /
  CHF au taux de référence de la BCE (réglable aussi sans compte) ;
- des comptes utilisateurs : devise, langue, thème clair/sombre, pays par défaut, masquage des petites lignes,
  personnes suivies.

## Démarrage

```bash
cp .env.example .env
sed -i "s/^JWT_SECRET=.*/JWT_SECRET=$(openssl rand -hex 32)/" .env
# renseigner SEC_USER_AGENT avec un nom et un e-mail de contact (exigé par la SEC)
docker compose up -d --build
```

Sous Windows (PowerShell, sans `openssl`) :

```powershell
Copy-Item .env.example .env
$bytes = New-Object byte[] 32; [System.Security.Cryptography.RandomNumberGenerator]::Create().GetBytes($bytes); $secret = -join ($bytes | ForEach-Object { $_.ToString("x2") })
$envText = (Get-Content .env -Raw) -replace '(?m)^JWT_SECRET=.*$', "JWT_SECRET=$secret"; [System.IO.File]::WriteAllText("$PWD\.env", $envText)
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

Offre Free / Pro : le plan gratuit montre les opérations des 30 derniers jours et les 10 premières lignes de
chaque portefeuille ; le plan Pro débloque l'historique complet, l'export CSV, les alertes (e-mail, Discord, SMS),
la console développeur (clés API), les courbes de surperformance (1/3/5 ans vs S&P 500, CAC 40, DAX…) et la vue
Insiders. Le changement de plan est simulé (bascule Gratuit / Pro dans l'en-tête). Compte de démonstration :
**admin / admin** (plan Pro) — mettre `DEMO_ADMIN=false` dans `.env` en production.

Photos : portraits officiels ou Wikidata récupérés automatiquement. Pour une personne sans portrait public,
déposer une image dont vous avez les droits dans `photos/<slug>.jpg` (le slug est la fin de l'URL du profil) puis :

```bash
docker compose run --rm -v ./photos:/photos market python -m market photos /photos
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
- Royaume-Uni : seuls les députés (registre des intérêts, sans montant : valeurs planchers de 70 000 £).
  Allemagne / Espagne : seuls les dirigeants (BaFin, CNMV) ; les déclarations des élus n'y sont pas exploitables.
- Les rapports 278-T de Donald Trump sont des scans : les lignes sont lues par OCR (tolérant aux erreurs).
- La HATVP publie des **photos** de patrimoine (pas de transactions) ; seules les sociétés reconnues dans
  `services/collector/collector/companies_eu.yaml` sont valorisées au cours de bourse.

Ceci n'est pas un conseil en investissement.
