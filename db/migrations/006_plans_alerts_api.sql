-- Offre Free / Pro : plan d'abonnement, compte admin (identifiant court), alertes, clés API, indices de référence.

ALTER TABLE users ADD COLUMN IF NOT EXISTS plan TEXT NOT NULL DEFAULT 'free';
ALTER TABLE users ADD COLUMN IF NOT EXISTS plan_since TIMESTAMPTZ;
ALTER TABLE users ADD COLUMN IF NOT EXISTS username TEXT;
ALTER TABLE users ADD COLUMN IF NOT EXISTS is_admin BOOLEAN NOT NULL DEFAULT FALSE;
DO $$ BEGIN
    ALTER TABLE users ADD CONSTRAINT users_plan_chk CHECK (plan IN ('free', 'pro'));
EXCEPTION WHEN duplicate_object THEN NULL; END $$;
CREATE UNIQUE INDEX IF NOT EXISTS users_username_uq ON users (lower(username)) WHERE username IS NOT NULL;

-- Alertes temps réel par personnalité (Pro) : e-mail, webhook Discord, SMS
CREATE TABLE IF NOT EXISTS user_alerts (
    id               BIGSERIAL PRIMARY KEY,
    user_id          BIGINT NOT NULL REFERENCES users(id) ON DELETE CASCADE,
    person_id        BIGINT NOT NULL REFERENCES persons(id) ON DELETE CASCADE,
    by_email         BOOLEAN NOT NULL DEFAULT TRUE,
    discord_webhook  TEXT,
    sms_number       TEXT,
    only_buys        BOOLEAN NOT NULL DEFAULT FALSE,
    created_at       TIMESTAMPTZ NOT NULL DEFAULT now(),
    last_checked_at  TIMESTAMPTZ NOT NULL DEFAULT now(),
    UNIQUE (user_id, person_id)
);

CREATE TABLE IF NOT EXISTS alert_deliveries (
    id             BIGSERIAL PRIMARY KEY,
    alert_id       BIGINT NOT NULL REFERENCES user_alerts(id) ON DELETE CASCADE,
    channel        TEXT NOT NULL,            -- email | discord | sms
    status         TEXT NOT NULL,            -- sent | failed | not_configured
    detail         TEXT,
    n_transactions INT NOT NULL DEFAULT 0,
    created_at     TIMESTAMPTZ NOT NULL DEFAULT now()
);
CREATE INDEX IF NOT EXISTS alert_deliveries_alert_idx ON alert_deliveries (alert_id, created_at DESC);

-- Clés API (console développeur, Pro) : seule l'empreinte SHA-256 est stockée
CREATE TABLE IF NOT EXISTS api_keys (
    id           BIGSERIAL PRIMARY KEY,
    user_id      BIGINT NOT NULL REFERENCES users(id) ON DELETE CASCADE,
    name         TEXT NOT NULL,
    prefix       TEXT NOT NULL,
    key_hash     TEXT NOT NULL UNIQUE,
    created_at   TIMESTAMPTZ NOT NULL DEFAULT now(),
    last_used_at TIMESTAMPTZ,
    revoked_at   TIMESTAMPTZ
);
CREATE INDEX IF NOT EXISTS api_keys_user_idx ON api_keys (user_id);

-- Cours de clôture des indices de référence (S&P 500, CAC 40, DAX…) pour les courbes de surperformance
CREATE TABLE IF NOT EXISTS benchmark_prices (
    symbol TEXT NOT NULL,
    date   DATE NOT NULL,
    close  NUMERIC(20, 6) NOT NULL,
    PRIMARY KEY (symbol, date)
);

-- date d'insertion des opérations (alertes : « nouvelles depuis le dernier passage »)
ALTER TABLE transactions ADD COLUMN IF NOT EXISTS created_at TIMESTAMPTZ NOT NULL DEFAULT now();
CREATE INDEX IF NOT EXISTS transactions_created_idx ON transactions (created_at);
