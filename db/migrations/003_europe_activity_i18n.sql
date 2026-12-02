-- v2 : Royaume-Uni / Allemagne / Espagne, statistiques d'activité, photos, langue et devises utilisateur

ALTER TABLE persons DROP CONSTRAINT IF EXISTS persons_country_check;
ALTER TABLE persons ADD CONSTRAINT persons_country_check
    CHECK (country IN ('US', 'CA', 'FR', 'IT', 'GB', 'DE', 'ES'));

-- photos : identifiant Wikidata et provenance de la photo
ALTER TABLE persons ADD COLUMN IF NOT EXISTS wikidata_id TEXT;
ALTER TABLE persons ADD COLUMN IF NOT EXISTS photo_source TEXT;
ALTER TABLE persons ADD COLUMN IF NOT EXISTS photo_checked_at TIMESTAMPTZ;
-- personne morale (fonds, holding) : pas de recherche de photo
ALTER TABLE persons ADD COLUMN IF NOT EXISTS is_entity BOOLEAN NOT NULL DEFAULT FALSE;

-- activité déclarée (utile pour les personnes dont seul le flux d'achats/ventes est connu)
ALTER TABLE person_stats ADD COLUMN IF NOT EXISTS n_buys INTEGER NOT NULL DEFAULT 0;
ALTER TABLE person_stats ADD COLUMN IF NOT EXISTS n_sells INTEGER NOT NULL DEFAULT 0;
ALTER TABLE person_stats ADD COLUMN IF NOT EXISTS buy_volume_usd NUMERIC(22,2) NOT NULL DEFAULT 0;
ALTER TABLE person_stats ADD COLUMN IF NOT EXISTS sell_volume_usd NUMERIC(22,2) NOT NULL DEFAULT 0;
ALTER TABLE person_stats ADD COLUMN IF NOT EXISTS first_activity DATE;
ALTER TABLE person_stats ADD COLUMN IF NOT EXISTS n_declared_holdings INTEGER NOT NULL DEFAULT 0;
ALTER TABLE person_stats ADD COLUMN IF NOT EXISTS profile_kind TEXT NOT NULL DEFAULT 'empty';
  -- portfolio : valorisation connue | activity : seulement des opérations | declared : participations sans montant

ALTER TABLE user_settings DROP CONSTRAINT IF EXISTS user_settings_currency_check;
ALTER TABLE user_settings ADD CONSTRAINT user_settings_currency_check
    CHECK (currency IN ('USD', 'EUR', 'CAD', 'GBP', 'CHF'));
ALTER TABLE user_settings DROP CONSTRAINT IF EXISTS user_settings_default_country_check;
ALTER TABLE user_settings ADD CONSTRAINT user_settings_default_country_check
    CHECK (default_country IN ('ALL', 'US', 'CA', 'FR', 'IT', 'GB', 'DE', 'ES'));
ALTER TABLE user_settings ADD COLUMN IF NOT EXISTS language CHAR(2) NOT NULL DEFAULT 'fr';
ALTER TABLE user_settings DROP CONSTRAINT IF EXISTS user_settings_language_check;
ALTER TABLE user_settings ADD CONSTRAINT user_settings_language_check CHECK (language IN ('fr', 'en'));

CREATE INDEX IF NOT EXISTS transactions_type_idx ON transactions (person_id, tx_type);
CREATE INDEX IF NOT EXISTS securities_isin_idx ON securities (isin);
