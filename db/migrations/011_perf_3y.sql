-- Performance 3 ans du portefeuille actuel (comme perf_1m / perf_1y / perf_5y, 007)
ALTER TABLE person_stats ADD COLUMN IF NOT EXISTS perf_3y NUMERIC(12,4);
CREATE INDEX IF NOT EXISTS person_stats_perf_3y_idx ON person_stats (perf_3y DESC NULLS LAST);
