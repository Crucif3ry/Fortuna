-- Score de convergence (market/convergence.py) : signaux d'achat indépendants sur un même titre en 30 jours
CREATE TABLE IF NOT EXISTS convergence_scores (
    security_id      BIGINT PRIMARY KEY REFERENCES securities(id) ON DELETE CASCADE,
    score            NUMERIC(8,2) NOT NULL DEFAULT 0,
    n_politicians    INT NOT NULL DEFAULT 0,
    n_insiders       INT NOT NULL DEFAULT 0,
    n_other_insiders INT NOT NULL DEFAULT 0,
    n_funds          INT NOT NULL DEFAULT 0,
    buy_usd          NUMERIC(22,2) NOT NULL DEFAULT 0,
    sell_usd         NUMERIC(22,2) NOT NULL DEFAULT 0,
    first_buy        DATE,
    last_buy         DATE,
    buyers           TEXT[] NOT NULL DEFAULT '{}',
    cancelled        BOOLEAN NOT NULL DEFAULT FALSE,   -- vente nette dans la fenêtre : score annulé
    window_start     DATE NOT NULL,
    window_end       DATE NOT NULL,
    computed_at      TIMESTAMPTZ NOT NULL DEFAULT now()
);
CREATE INDEX IF NOT EXISTS convergence_scores_score_idx ON convergence_scores (score DESC);

-- Alertes : seulement quand le titre a un score de convergence au moins égal à ce seuil (0 = pas de filtre)
ALTER TABLE user_alerts ADD COLUMN IF NOT EXISTS min_convergence INT NOT NULL DEFAULT 0;
