-- Splits d'actions (pour ramener les quantités déclarées historiques à la base actuelle des cours)
CREATE TABLE IF NOT EXISTS splits (
    security_id BIGINT NOT NULL REFERENCES securities(id) ON DELETE CASCADE,
    date        DATE NOT NULL,
    ratio       NUMERIC(20,10) NOT NULL,   -- 4 pour un split 4:1
    PRIMARY KEY (security_id, date)
);

-- État des tâches planifiées (dernier calcul, etc.)
CREATE TABLE IF NOT EXISTS job_state (
    key        TEXT PRIMARY KEY,
    value      TEXT,
    updated_at TIMESTAMPTZ NOT NULL DEFAULT now()
);

ALTER TABLE securities ADD COLUMN IF NOT EXISTS price_checked_at TIMESTAMPTZ;
ALTER TABLE person_stats ADD COLUMN IF NOT EXISTS unlisted_value_usd NUMERIC(22,2) NOT NULL DEFAULT 0;
