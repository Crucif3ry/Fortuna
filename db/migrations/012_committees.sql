-- Commissions parlementaires des élus américains (unitedstates/congress-legislators) et secteurs qu'elles régulent
CREATE TABLE IF NOT EXISTS committees (
    id          TEXT PRIMARY KEY,                 -- thomas_id : SSAS, HSBA…
    chamber     TEXT NOT NULL,                    -- house | senate | joint
    name        TEXT NOT NULL,                    -- nom officiel (anglais)
    label_fr    TEXT,
    label_en    TEXT,
    sectors     TEXT[] NOT NULL DEFAULT '{}',     -- secteurs (libellés de fortuna_common/sectors.py) sous sa juridiction
    updated_at  TIMESTAMPTZ NOT NULL DEFAULT now()
);

CREATE TABLE IF NOT EXISTS person_committees (
    person_id    BIGINT NOT NULL REFERENCES persons(id) ON DELETE CASCADE,
    committee_id TEXT NOT NULL REFERENCES committees(id) ON DELETE CASCADE,
    role         TEXT,                            -- Chairman, Ranking Member…
    rank         INT,
    updated_at   TIMESTAMPTZ NOT NULL DEFAULT now(),
    PRIMARY KEY (person_id, committee_id)
);
CREATE INDEX IF NOT EXISTS person_committees_committee_idx ON person_committees (committee_id);

-- alerte : seulement les opérations sur un secteur régulé par une commission de l'élu
ALTER TABLE user_alerts ADD COLUMN IF NOT EXISTS only_committee BOOLEAN NOT NULL DEFAULT FALSE;
