-- Indices de performance par période (portefeuille actuel, achat-conservation) : 1 mois, 1 an, 5 ans
ALTER TABLE person_stats ADD COLUMN IF NOT EXISTS perf_1m NUMERIC(12,4);
ALTER TABLE person_stats ADD COLUMN IF NOT EXISTS perf_1y NUMERIC(12,4);
ALTER TABLE person_stats ADD COLUMN IF NOT EXISTS perf_5y NUMERIC(12,4);
ALTER TABLE person_stats ADD COLUMN IF NOT EXISTS perf_coverage_pct NUMERIC(6,2);
CREATE INDEX IF NOT EXISTS person_stats_perf_1y_idx ON person_stats (perf_1y DESC NULLS LAST);
-- historique de cours rattrapé sur 5 ans (une seule fois par titre) pour la performance 5 ans
ALTER TABLE securities ADD COLUMN IF NOT EXISTS price_backfill_at TIMESTAMPTZ;
