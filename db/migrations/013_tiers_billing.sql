-- Trois paliers (Gratuit / Pro / Business), facturation Stripe, Top 10 gratuit, quotas de l'API Business.

-- palier Business
ALTER TABLE users DROP CONSTRAINT IF EXISTS users_plan_chk;
DO $$ BEGIN
    ALTER TABLE users ADD CONSTRAINT users_plan_chk CHECK (plan IN ('free', 'pro', 'business'));
EXCEPTION WHEN duplicate_object THEN NULL; END $$;

-- abonnement Stripe (rempli par le webhook ; vide en simulation)
ALTER TABLE users ADD COLUMN IF NOT EXISTS stripe_customer_id TEXT;
ALTER TABLE users ADD COLUMN IF NOT EXISTS stripe_subscription_id TEXT;
ALTER TABLE users ADD COLUMN IF NOT EXISTS billing_interval TEXT;          -- month | year
ALTER TABLE users ADD COLUMN IF NOT EXISTS plan_until TIMESTAMPTZ;         -- fin de la période payée
CREATE UNIQUE INDEX IF NOT EXISTS users_stripe_customer_idx ON users (stripe_customer_id)
    WHERE stripe_customer_id IS NOT NULL;

-- événements Stripe déjà traités (le webhook peut être rejoué)
CREATE TABLE IF NOT EXISTS billing_events (
    id          TEXT PRIMARY KEY,                 -- evt_…
    type        TEXT NOT NULL,
    user_id     BIGINT REFERENCES users(id) ON DELETE SET NULL,
    received_at TIMESTAMPTZ NOT NULL DEFAULT now()
);

-- gratuit : Top 10 des personnalités ; free_pinned = profil toujours inclus (choix éditorial)
ALTER TABLE persons ADD COLUMN IF NOT EXISTS free_pinned BOOLEAN NOT NULL DEFAULT FALSE;

-- quotas des clés API (Business) : 100 000 requêtes / mois, 60 / minute
CREATE TABLE IF NOT EXISTS api_usage (
    key_id  BIGINT NOT NULL REFERENCES api_keys(id) ON DELETE CASCADE,
    period  DATE NOT NULL,                        -- premier jour du mois
    n       BIGINT NOT NULL DEFAULT 0,
    PRIMARY KEY (key_id, period)
);
CREATE TABLE IF NOT EXISTS api_usage_minute (
    key_id  BIGINT NOT NULL REFERENCES api_keys(id) ON DELETE CASCADE,
    minute  TIMESTAMPTZ NOT NULL,
    n       INT NOT NULL DEFAULT 0,
    PRIMARY KEY (key_id, minute)
);
