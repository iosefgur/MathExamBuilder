-- 005: extraction priority (lower = sooner), so the daily LLM quota goes to the folders chosen first
ALTER TABLE source_files ADD COLUMN priority smallint NOT NULL DEFAULT 100;
CREATE INDEX idx_source_files_queue ON source_files (status, priority, id);

-- 'extracting' = claimed by one process (worker or CLI), so a file is never extracted twice at once
ALTER TABLE source_files DROP CONSTRAINT source_files_status_check;
ALTER TABLE source_files ADD CONSTRAINT source_files_status_check
    CHECK (status IN ('new', 'staged', 'extracting', 'extracted', 'indexed', 'failed',
                      'skipped_language', 'skipped_unsupported', 'skipped_twin', 'skipped_excluded'));
