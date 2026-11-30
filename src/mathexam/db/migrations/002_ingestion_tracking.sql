-- 002: change tracking for sources (Drive file id/version) and options for each job

ALTER TABLE source_file_locations
    ADD COLUMN external_id      text,   -- Google Drive file id
    ADD COLUMN external_version text;   -- Drive modifiedTime|version; NULL for local files
CREATE UNIQUE INDEX idx_locations_external_id ON source_file_locations (external_id)
    WHERE external_id IS NOT NULL;

ALTER TABLE ingestion_jobs
    ADD COLUMN options jsonb NOT NULL DEFAULT '{}';   -- e.g. {"retry_failed": true}

CREATE INDEX idx_jobs_status ON ingestion_jobs (status, id);
