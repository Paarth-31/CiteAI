ALTER TABLE legal_case_aliases ADD COLUMN IF NOT EXISTS match_mentions boolean NOT NULL DEFAULT true;
