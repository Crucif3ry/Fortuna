-- Fortuna — schéma initial
CREATE EXTENSION IF NOT EXISTS pg_trgm;
CREATE EXTENSION IF NOT EXISTS unaccent;

-- unaccent() n'est pas IMMUTABLE : wrapper pour pouvoir l'indexer
CREATE OR REPLACE FUNCTION f_unaccent(text) RETURNS text
LANGUAGE sql IMMUTABLE PARALLEL SAFE STRICT AS
$$ SELECT public.unaccent('public.unaccent', $1) $$;

-- ---------------------------------------------------------------- personnes
CREATE TABLE IF NOT EXISTS persons (
    id              BIGSERIAL PRIMARY KEY,
    slug            TEXT NOT NULL UNIQUE,
    full_name       TEXT NOT NULL,
    category        TEXT NOT NULL CHECK (category IN ('politician', 'investor', 'executive')),
    country         CHAR(2) NOT NULL CHECK (country IN ('US', 'CA', 'FR', 'IT')),
    role            TEXT,            -- "Représentant (CA-11)", "Sénateur", "CEO Tesla", ...
    organization    TEXT,            -- fonds / entreprise / chambre
    party           TEXT,
    photo_url       TEXT,
    is_demo         BOOLEAN NOT NULL DEFAULT FALSE,
    created_at      TIMESTAMPTZ NOT NULL DEFAULT now(),
    updated_at      TIMESTAMPTZ NOT NULL DEFAULT now()
);
CREATE INDEX IF NOT EXISTS persons_name_trgm ON persons USING gin (f_unaccent(lower(full_name)) gin_trgm_ops);
CREATE INDEX IF NOT EXISTS persons_country_idx ON persons (country, category);

-- identifiants externes d'une personne, par source (CIK SEC, nom House, id HATVP...)
CREATE TABLE IF NOT EXISTS person_identifiers (
    person_id   BIGINT NOT NULL REFERENCES persons(id) ON DELETE CASCADE,
    source      TEXT NOT NULL,
    external_id TEXT NOT NULL,
    PRIMARY KEY (source, external_id)
);
CREATE INDEX IF NOT EXISTS person_identifiers_person_idx ON person_identifiers (person_id);

-- ---------------------------------------------------------------- titres
CREATE TABLE IF NOT EXISTS securities (
    id            BIGSERIAL PRIMARY KEY,
    ticker        TEXT,                 -- symbole "natif" (GOOGL, MC, ENI)
    market_symbol TEXT UNIQUE,          -- symbole de cotation pour les cours (GOOGL, MC.PA, ENI.MI)
    name          TEXT NOT NULL,
    cusip         TEXT UNIQUE,
    isin          TEXT,
    cik           TEXT,
    figi          TEXT,
    sector        TEXT,
    industry      TEXT,
    sic           INTEGER,
    exchange      TEXT,
    country       CHAR(2),
    currency      CHAR(3) NOT NULL DEFAULT 'USD',
    enriched_at   TIMESTAMPTZ,
    created_at    TIMESTAMPTZ NOT NULL DEFAULT now()
);
CREATE INDEX IF NOT EXISTS securities_ticker_idx ON securities (upper(ticker));
CREATE INDEX IF NOT EXISTS securities_name_trgm ON securities USING gin (f_unaccent(lower(name)) gin_trgm_ops);

-- ---------------------------------------------------------------- données déclarées
-- Transactions déclarées (STOCK Act House/Senate, Form 4, AMF)
CREATE TABLE IF NOT EXISTS transactions (
    id                BIGSERIAL PRIMARY KEY,
    person_id         BIGINT NOT NULL REFERENCES persons(id) ON DELETE CASCADE,
    security_id       BIGINT REFERENCES securities(id) ON DELETE SET NULL,
    source            TEXT NOT NULL,        -- us_house | us_senate | sec_form4 | fr_amf
    source_ref        TEXT NOT NULL,        -- identifiant unique dans la source
    source_url        TEXT,
    tx_date           DATE NOT NULL,
    filed_date        DATE,
    tx_type           TEXT NOT NULL CHECK (tx_type IN ('BUY','SELL','EXCHANGE','GRANT','EXERCISE','GIFT','OTHER')),
    shares            NUMERIC(24,6),        -- nombre de titres si connu
    price             NUMERIC(20,6),        -- prix unitaire si connu (devise du titre)
    amount_min        NUMERIC(20,2),        -- fourchette STOCK Act
    amount_max        NUMERIC(20,2),
    amount            NUMERIC(20,2),        -- montant estimé (milieu de fourchette ou shares*price)
    currency          CHAR(3) NOT NULL DEFAULT 'USD',
    shares_after      NUMERIC(24,6),        -- Form 4 : titres détenus après l'opération
    ownership         TEXT,                 -- SP / JT / DC / D / I ...
    asset_description TEXT NOT NULL,
    raw               JSONB,
    created_at        TIMESTAMPTZ NOT NULL DEFAULT now(),
    UNIQUE (source, source_ref)
);
CREATE INDEX IF NOT EXISTS transactions_person_idx ON transactions (person_id, tx_date DESC);
CREATE INDEX IF NOT EXISTS transactions_security_idx ON transactions (security_id, tx_date DESC);
CREATE INDEX IF NOT EXISTS transactions_date_idx ON transactions (tx_date DESC);

-- Photos de portefeuille déclarées (13F trimestriel, participations HATVP)
CREATE TABLE IF NOT EXISTS holdings (
    id                BIGSERIAL PRIMARY KEY,
    person_id         BIGINT NOT NULL REFERENCES persons(id) ON DELETE CASCADE,
    security_id       BIGINT REFERENCES securities(id) ON DELETE SET NULL,
    source            TEXT NOT NULL,        -- sec_13f | fr_hatvp
    source_ref        TEXT NOT NULL,        -- n° de dépôt / déclaration
    source_url        TEXT,
    as_of_date        DATE NOT NULL,        -- date de la photo (fin de trimestre, date de dépôt)
    filed_date        DATE,
    shares            NUMERIC(24,6),
    value             NUMERIC(22,2),        -- valeur déclarée (devise ci-dessous)
    currency          CHAR(3) NOT NULL DEFAULT 'USD',
    asset_description TEXT NOT NULL,
    line_no           INTEGER NOT NULL DEFAULT 0,
    raw               JSONB,
    created_at        TIMESTAMPTZ NOT NULL DEFAULT now(),
    UNIQUE (source, source_ref, line_no)
);
CREATE INDEX IF NOT EXISTS holdings_person_idx ON holdings (person_id, source, as_of_date DESC);
CREATE INDEX IF NOT EXISTS holdings_security_idx ON holdings (security_id);

-- Documents déjà traités (pour ne pas re-télécharger)
CREATE TABLE IF NOT EXISTS ingested_documents (
    source      TEXT NOT NULL,
    doc_id      TEXT NOT NULL,
    status      TEXT NOT NULL DEFAULT 'ok',  -- ok | skipped | error
    detail      TEXT,
    ingested_at TIMESTAMPTZ NOT NULL DEFAULT now(),
    PRIMARY KEY (source, doc_id)
);

CREATE TABLE IF NOT EXISTS ingest_runs (
    id          BIGSERIAL PRIMARY KEY,
    source      TEXT NOT NULL,
    started_at  TIMESTAMPTZ NOT NULL DEFAULT now(),
    finished_at TIMESTAMPTZ,
    status      TEXT NOT NULL DEFAULT 'running',
    inserted    INTEGER NOT NULL DEFAULT 0,
    message     TEXT
);

-- ---------------------------------------------------------------- marché
CREATE TABLE IF NOT EXISTS prices (
    security_id BIGINT NOT NULL REFERENCES securities(id) ON DELETE CASCADE,
    date        DATE NOT NULL,
    close       NUMERIC(20,6) NOT NULL,
    PRIMARY KEY (security_id, date)
);

CREATE TABLE IF NOT EXISTS fx_rates (
    currency CHAR(3) NOT NULL,      -- 1 unité de `currency` = rate_usd USD
    date     DATE NOT NULL,
    rate_usd NUMERIC(20,8) NOT NULL,
    PRIMARY KEY (currency, date)
);

-- ---------------------------------------------------------------- analytique (calculée par market)
CREATE TABLE IF NOT EXISTS positions (
    person_id       BIGINT NOT NULL REFERENCES persons(id) ON DELETE CASCADE,
    security_id     BIGINT NOT NULL REFERENCES securities(id) ON DELETE CASCADE,
    shares          NUMERIC(24,6),
    avg_cost_usd    NUMERIC(20,6),
    cost_usd        NUMERIC(22,2),
    price_usd       NUMERIC(20,6),
    value_usd       NUMERIC(22,2) NOT NULL,
    unrealized_usd  NUMERIC(22,2),
    realized_usd    NUMERIC(22,2) NOT NULL DEFAULT 0,
    perf_pct        NUMERIC(12,4),
    weight_pct      NUMERIC(8,4),
    basis           TEXT NOT NULL,          -- holdings | transactions
    as_of           DATE,
    first_date      DATE,
    computed_at     TIMESTAMPTZ NOT NULL DEFAULT now(),
    PRIMARY KEY (person_id, security_id)
);
CREATE INDEX IF NOT EXISTS positions_security_idx ON positions (security_id);

CREATE TABLE IF NOT EXISTS person_stats (
    person_id          BIGINT PRIMARY KEY REFERENCES persons(id) ON DELETE CASCADE,
    total_value_usd    NUMERIC(22,2) NOT NULL DEFAULT 0,
    total_cost_usd     NUMERIC(22,2) NOT NULL DEFAULT 0,
    unrealized_usd     NUMERIC(22,2) NOT NULL DEFAULT 0,
    realized_usd       NUMERIC(22,2) NOT NULL DEFAULT 0,
    perf_pct           NUMERIC(12,4),
    n_positions        INTEGER NOT NULL DEFAULT 0,
    n_transactions     INTEGER NOT NULL DEFAULT 0,
    last_activity      DATE,
    top_sector         TEXT,
    computed_at        TIMESTAMPTZ NOT NULL DEFAULT now()
);

-- ---------------------------------------------------------------- comptes utilisateurs
CREATE TABLE IF NOT EXISTS users (
    id            BIGSERIAL PRIMARY KEY,
    email         TEXT NOT NULL UNIQUE,
    password_hash TEXT NOT NULL,
    display_name  TEXT NOT NULL,
    created_at    TIMESTAMPTZ NOT NULL DEFAULT now(),
    last_login_at TIMESTAMPTZ
);

CREATE TABLE IF NOT EXISTS user_settings (
    user_id             BIGINT PRIMARY KEY REFERENCES users(id) ON DELETE CASCADE,
    currency            CHAR(3) NOT NULL DEFAULT 'USD' CHECK (currency IN ('USD','EUR','CAD')),
    theme               TEXT NOT NULL DEFAULT 'system' CHECK (theme IN ('system','light','dark')),
    default_country     TEXT NOT NULL DEFAULT 'ALL' CHECK (default_country IN ('ALL','US','CA','FR','IT')),
    hide_small_positions BOOLEAN NOT NULL DEFAULT FALSE,
    email_alerts        BOOLEAN NOT NULL DEFAULT FALSE,
    updated_at          TIMESTAMPTZ NOT NULL DEFAULT now()
);

CREATE TABLE IF NOT EXISTS user_favorites (
    user_id    BIGINT NOT NULL REFERENCES users(id) ON DELETE CASCADE,
    person_id  BIGINT NOT NULL REFERENCES persons(id) ON DELETE CASCADE,
    created_at TIMESTAMPTZ NOT NULL DEFAULT now(),
    PRIMARY KEY (user_id, person_id)
);
