-- Photos de profil mises en cache côté serveur (servies par l'API, sans dépendre de l'hôte d'origine)
CREATE TABLE IF NOT EXISTS person_photos (
    person_id    BIGINT PRIMARY KEY REFERENCES persons(id) ON DELETE CASCADE,
    content_type TEXT NOT NULL,
    data         BYTEA NOT NULL,
    source_url   TEXT NOT NULL,
    fetched_at   TIMESTAMPTZ NOT NULL DEFAULT now()
);
