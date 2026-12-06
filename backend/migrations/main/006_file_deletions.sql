CREATE TABLE IF NOT EXISTS file_deletions (
    storage_key varchar(255) PRIMARY KEY,
    next_attempt_at timestamptz NOT NULL DEFAULT now()
);
