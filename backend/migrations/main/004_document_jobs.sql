CREATE TABLE IF NOT EXISTS document_jobs (
    id uuid PRIMARY KEY,
    document_id uuid NOT NULL REFERENCES documents(id) ON DELETE CASCADE,
    action varchar(16) NOT NULL CHECK (action IN ('analyze', 'index')),
    status varchar(16) NOT NULL CHECK (status IN ('queued', 'running', 'completed', 'failed')),
    force boolean NOT NULL DEFAULT false,
    attempts integer NOT NULL DEFAULT 0,
    result jsonb,
    error varchar(250),
    created_at timestamptz NOT NULL DEFAULT now(),
    started_at timestamptz
);
CREATE UNIQUE INDEX IF NOT EXISTS document_jobs_one_active
    ON document_jobs (document_id) WHERE status IN ('queued', 'running');
CREATE INDEX IF NOT EXISTS document_jobs_queue
    ON document_jobs (status, created_at);
