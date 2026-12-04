-- Photo de profil des utilisateurs : vignette JPEG 256 px ré-encodée par le service auth.
-- Servie publiquement par une clé aléatoire (jamais l'id du compte), changée à chaque envoi.
CREATE TABLE IF NOT EXISTS user_avatars (
    user_id    INT PRIMARY KEY REFERENCES users(id) ON DELETE CASCADE,
    avatar_key TEXT NOT NULL UNIQUE,
    image      BYTEA NOT NULL,
    updated_at TIMESTAMPTZ NOT NULL DEFAULT now()
);

-- Vignette 96 px des portraits (listes, fil d'activité) : bien plus légère que la 320 px des profils
ALTER TABLE person_photos ADD COLUMN IF NOT EXISTS data_sm BYTEA;
