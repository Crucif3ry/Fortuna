-- AMF : un achat « hors plateforme de négociation » (bloc, gré à gré, opération intra-familiale) n'est pas un achat au
-- marché libre, pas plus qu'une opération sur un autre instrument que l'action (droits préférentiels, options, parts de
-- FCPE : pas de titre rattaché). La colonne calculée open_market (009) est redéfinie pour fr_amf.
-- Idempotent : on ne la recrée que si sa définition ne mentionne pas encore off_market.
DO $$
BEGIN
    IF NOT EXISTS (
        SELECT 1 FROM pg_attrdef d
        JOIN pg_attribute a ON a.attrelid = d.adrelid AND a.attnum = d.adnum
        WHERE d.adrelid = 'transactions'::regclass AND a.attname = 'open_market'
          AND position('off_market' in pg_get_expr(d.adbin, d.adrelid)) > 0
    ) THEN
        ALTER TABLE transactions DROP COLUMN IF EXISTS open_market CASCADE;
        ALTER TABLE transactions ADD COLUMN open_market BOOLEAN GENERATED ALWAYS AS (
            tx_type IN ('BUY', 'SELL') AND NOT is_planned AND CASE source
                WHEN 'sec_form4' THEN COALESCE(raw->>'code', '') IN ('P', 'S')
                WHEN 'de_bafin' THEN NOT starts_with(lower(COALESCE(raw->>'kind', '')), 'zeichnung')
                WHEN 'es_cnmv' THEN NOT starts_with(lower(COALESCE(raw->>'nature', '')), 'suscripci')
                WHEN 'fr_amf' THEN NOT starts_with(lower(COALESCE(raw->>'nature', '')), 'souscription')
                                   AND COALESCE(raw->>'off_market', 'false') <> 'true' AND security_id IS NOT NULL
                ELSE TRUE
            END
        ) STORED;
    END IF;
END $$;

CREATE INDEX IF NOT EXISTS transactions_open_buy_idx ON transactions (tx_date DESC)
    WHERE open_market AND tx_type = 'BUY';

-- radar : opérations AMF par émetteur et par date
CREATE INDEX IF NOT EXISTS transactions_amf_issuer_idx ON transactions ((raw->>'issuer'), tx_date DESC)
    WHERE source = 'fr_amf';
