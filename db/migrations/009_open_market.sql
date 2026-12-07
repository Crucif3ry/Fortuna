-- Filtre « achat réel » : opérations sur le marché libre, hors rémunération (attributions, exercices, dons)
-- et hors plans de cession programmés (règle 10b5-1, Form 4 depuis avril 2023).
ALTER TABLE transactions ADD COLUMN IF NOT EXISTS is_planned BOOLEAN NOT NULL DEFAULT FALSE;

-- Colonne calculée (une seule définition, en base) : achat ou vente au marché, discrétionnaire.
--   Form 4 : codes P (achat au marché) et S (vente au marché) seulement ;
--   BaFin / CNMV / AMF : souscriptions (augmentation de capital) exclues ;
--   STOCK Act, OGE : les élus achètent et vendent toujours au marché.
ALTER TABLE transactions ADD COLUMN IF NOT EXISTS open_market BOOLEAN GENERATED ALWAYS AS (
    tx_type IN ('BUY', 'SELL') AND NOT is_planned AND CASE source
        WHEN 'sec_form4' THEN COALESCE(raw->>'code', '') IN ('P', 'S')
        WHEN 'de_bafin' THEN NOT starts_with(lower(COALESCE(raw->>'kind', '')), 'zeichnung')
        WHEN 'es_cnmv' THEN NOT starts_with(lower(COALESCE(raw->>'nature', '')), 'suscripci')
        WHEN 'fr_amf' THEN NOT starts_with(lower(COALESCE(raw->>'nature', '')), 'souscription')
        ELSE TRUE
    END
) STORED;

CREATE INDEX IF NOT EXISTS transactions_open_buy_idx ON transactions (tx_date DESC)
    WHERE open_market AND tx_type = 'BUY';

-- Alertes : seulement les achats/ventes au marché libre (hors rémunération et plans 10b5-1)
ALTER TABLE user_alerts ADD COLUMN IF NOT EXISTS only_open_market BOOLEAN NOT NULL DEFAULT FALSE;
