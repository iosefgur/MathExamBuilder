-- 003: content fingerprint for Word documents (sha256 of word/document.xml).
-- Google Docs exports and re-saved copies differ byte-for-byte (zip timestamps, metadata) even when
-- their content is identical, so the file sha256 alone misses those duplicates.
ALTER TABLE source_files ADD COLUMN content_fp char(64);
CREATE INDEX idx_source_files_content_fp ON source_files (content_fp) WHERE content_fp IS NOT NULL;
