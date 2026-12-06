ALTER TABLE documents ADD COLUMN IF NOT EXISTS storage_key varchar(255);
CREATE UNIQUE INDEX IF NOT EXISTS uq_documents_storage_key ON documents (storage_key);

-- Migrate generated legacy names only when there is one owner record.
-- A URL-only record is never allowed to nominate a new storage key.
WITH unique_paths AS (
    SELECT file_url FROM documents
    WHERE file_url ~ '^/uploads/[a-f0-9]{32}_[A-Za-z0-9_.-]{1,222}$'
    GROUP BY file_url HAVING count(*) = 1
)
UPDATE documents AS d
SET storage_key = substr(d.file_url, length('/uploads/') + 1)
FROM unique_paths
WHERE d.file_url = unique_paths.file_url AND d.storage_key IS NULL;
