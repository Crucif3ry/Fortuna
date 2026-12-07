-- Boîte d'envoi (démo sans fournisseur + journal des envois), récap hebdomadaire « Le Récap des Insiders »,
-- marque blanche Business (bot Telegram, nom affiché sur Discord / Telegram et sur les cartes PNG).

-- tout message sortant : envoyé (sent), gardé en démo faute de fournisseur (outbox) ou en échec (failed)
CREATE TABLE IF NOT EXISTS outbox (
    id          BIGSERIAL PRIMARY KEY,
    user_id     BIGINT REFERENCES users(id) ON DELETE SET NULL,
    channel     TEXT NOT NULL,                    -- email | sms | discord | telegram
    kind        TEXT NOT NULL DEFAULT 'alert',    -- alert | digest | confirm | test
    recipient   TEXT NOT NULL,
    subject     TEXT,
    body        TEXT NOT NULL,
    html        TEXT,
    image       BYTEA,                            -- carte PNG jointe
    status      TEXT NOT NULL,
    detail      TEXT,
    created_at  TIMESTAMPTZ NOT NULL DEFAULT now()
);
CREATE INDEX IF NOT EXISTS outbox_created_idx ON outbox (created_at DESC);

-- abonnés au récap hebdomadaire (gratuit, avec ou sans compte) ; jeton = confirmation et désinscription en un clic
CREATE TABLE IF NOT EXISTS digest_subscribers (
    id               BIGSERIAL PRIMARY KEY,
    email            TEXT NOT NULL UNIQUE,
    user_id          BIGINT REFERENCES users(id) ON DELETE CASCADE,
    lang             TEXT NOT NULL DEFAULT 'fr',
    token            TEXT NOT NULL UNIQUE,
    confirmed_at     TIMESTAMPTZ,
    unsubscribed_at  TIMESTAMPTZ,
    last_sent_week   DATE,
    created_at       TIMESTAMPTZ NOT NULL DEFAULT now()
);

-- numéros publiés (une ligne par semaine) : idempotence de l'envoi et archive publique
CREATE TABLE IF NOT EXISTS digest_issues (
    week        DATE PRIMARY KEY,                  -- lundi de la semaine couverte
    data        JSONB NOT NULL,                    -- données du gabarit (top 5, chiffres de la semaine)
    image       BYTEA,
    n_sent      INT NOT NULL DEFAULT 0,
    created_at  TIMESTAMPTZ NOT NULL DEFAULT now()
);

-- marque blanche (Business) : bot Telegram de l'abonné, nom affiché
CREATE TABLE IF NOT EXISTS user_branding (
    user_id             BIGINT PRIMARY KEY REFERENCES users(id) ON DELETE CASCADE,
    brand_name          TEXT,
    telegram_bot_token  TEXT,                      -- jamais renvoyé au navigateur (masqué)
    telegram_chat_id    TEXT,
    updated_at          TIMESTAMPTZ NOT NULL DEFAULT now()
);

ALTER TABLE user_alerts ADD COLUMN IF NOT EXISTS by_telegram BOOLEAN NOT NULL DEFAULT FALSE;
