-- Valeurs planchers (registre britannique : « plus de 70 000 £ ») : la valorisation est un minimum
ALTER TABLE positions ADD COLUMN IF NOT EXISTS is_floor BOOLEAN NOT NULL DEFAULT FALSE;
ALTER TABLE person_stats ADD COLUMN IF NOT EXISTS has_floor_values BOOLEAN NOT NULL DEFAULT FALSE;
