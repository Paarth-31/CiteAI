CREATE TABLE IF NOT EXISTS legal_case_aliases (
    corpus_document_id uuid NOT NULL REFERENCES corpus_documents(id) ON DELETE CASCADE,
    alias varchar(255) NOT NULL,
    PRIMARY KEY (corpus_document_id, alias)
);
CREATE INDEX IF NOT EXISTS legal_case_alias_lookup ON legal_case_aliases (alias);

CREATE TABLE IF NOT EXISTS legal_edges (
    source_id uuid NOT NULL REFERENCES corpus_documents(id) ON DELETE CASCADE,
    target_id uuid REFERENCES corpus_documents(id) ON DELETE CASCADE,
    provision varchar(140),
    relationship varchar(24) NOT NULL,
    evidence_id uuid NOT NULL REFERENCES corpus_chunks(id) ON DELETE CASCADE,
    CHECK ((relationship = 'CITES' AND target_id IS NOT NULL AND provision IS NULL)
        OR (relationship IN ('REFERENCES', 'INTERPRETS') AND target_id IS NULL AND provision IS NOT NULL)),
    UNIQUE NULLS NOT DISTINCT (source_id, target_id, provision, relationship, evidence_id)
);
CREATE INDEX IF NOT EXISTS legal_edges_source ON legal_edges (source_id);
CREATE INDEX IF NOT EXISTS legal_edges_target ON legal_edges (target_id) WHERE target_id IS NOT NULL;
CREATE INDEX IF NOT EXISTS corpus_chunks_fts
    ON corpus_chunks USING gin (to_tsvector('english', chunk_text));
