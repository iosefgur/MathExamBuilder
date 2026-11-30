-- 006: phase 3 indexing — grade from questionnaire, near-duplicate score, stale-vector trigger

-- The grade a questionnaire is normally taken in. When set, it overrides the extracted grade
-- (user decision 2026-11-30: 35371 -> 11, 35372 -> 12). NULL = don't derive a grade.
ALTER TABLE ref_bagrut ADD COLUMN typical_grade smallint CHECK (typical_grade BETWEEN 7 AND 12);
UPDATE ref_bagrut SET typical_grade = 11 WHERE code = '35371';
UPDATE ref_bagrut SET typical_grade = 12 WHERE code = '35372';

-- Cosine similarity to near_duplicate_of, set by the near-duplicate check.
ALTER TABLE exercises ADD COLUMN near_duplicate_score real;

-- A change to the text, topics or domain makes the search vector stale: clear it so the
-- indexer rebuilds it (unless the same UPDATE writes a new vector).
CREATE FUNCTION exercises_stale_embedding() RETURNS trigger LANGUAGE plpgsql AS $$
BEGIN
    IF (NEW.hebrew_latex_text IS DISTINCT FROM OLD.hebrew_latex_text
        OR NEW.topics IS DISTINCT FROM OLD.topics
        OR NEW.domain IS DISTINCT FROM OLD.domain)
       AND NEW.embedding IS NOT DISTINCT FROM OLD.embedding THEN
        NEW.embedding := NULL;
    END IF;
    RETURN NEW;
END $$;
CREATE TRIGGER trg_exercises_stale_embedding BEFORE UPDATE ON exercises
    FOR EACH ROW EXECUTE FUNCTION exercises_stale_embedding();

CREATE INDEX idx_ex_no_embedding ON exercises (id) WHERE embedding IS NULL;
