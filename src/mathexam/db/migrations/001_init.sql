-- 001_init: core schema for the Hebrew math exercise bank
CREATE EXTENSION IF NOT EXISTS vector;
CREATE EXTENSION IF NOT EXISTS pg_trgm;

-- ---------------------------------------------------------------
-- Reference tables (canonical codes, see skill israeli-math-curriculum)
-- ---------------------------------------------------------------
CREATE TABLE ref_level (
    code      text PRIMARY KEY,
    label_he  text NOT NULL,
    min_grade smallint NOT NULL,
    max_grade smallint NOT NULL
);

CREATE TABLE ref_domain (
    code     text PRIMARY KEY,
    label_he text NOT NULL
);

CREATE TABLE ref_source_type (
    code     text PRIMARY KEY,
    label_he text NOT NULL
);

-- Known questionnaires. exercises.bagrut_code is NOT a foreign key on purpose,
-- so unknown raw codes (e.g. '173') can be stored and flagged for review.
CREATE TABLE ref_bagrut (
    code     text PRIMARY KEY,
    level    text NOT NULL REFERENCES ref_level(code),
    label_he text,
    verified boolean NOT NULL DEFAULT false
);

-- ---------------------------------------------------------------
-- Ingestion
-- ---------------------------------------------------------------
CREATE TABLE ingestion_jobs (
    id          bigserial PRIMARY KEY,
    source_uri  text NOT NULL,
    source_kind text NOT NULL CHECK (source_kind IN ('local', 'nas', 'gdrive')),
    dry_run     boolean NOT NULL DEFAULT false,
    status      text NOT NULL DEFAULT 'queued'
                CHECK (status IN ('queued', 'running', 'done', 'failed', 'cancelled')),
    stats       jsonb NOT NULL DEFAULT '{}',
    error       text,
    started_at  timestamptz,
    finished_at timestamptz,
    created_at  timestamptz NOT NULL DEFAULT now()
);

-- One row per unique file content (sha256).
CREATE TABLE source_files (
    id          bigserial PRIMARY KEY,
    sha256      char(64) NOT NULL UNIQUE,
    drive_md5   text,
    file_name   text NOT NULL,
    file_ext    text NOT NULL,
    size_bytes  bigint,
    status      text NOT NULL DEFAULT 'new'
                CHECK (status IN ('new', 'staged', 'extracted', 'indexed', 'failed',
                                  'skipped_language', 'skipped_unsupported', 'skipped_twin',
                                  'skipped_excluded')),
    skip_reason text,
    error       text,
    attempts    smallint NOT NULL DEFAULT 0,
    hints       jsonb NOT NULL DEFAULT '{}',   -- grade/level/bagrut/year/source_type parsed from path
    staged_path text,                          -- local copy used for processing (Drive downloads, .doc->.docx)
    job_id      bigint REFERENCES ingestion_jobs(id),
    created_at  timestamptz NOT NULL DEFAULT now(),
    updated_at  timestamptz NOT NULL DEFAULT now()
);
CREATE INDEX idx_source_files_status ON source_files (status);
CREATE INDEX idx_source_files_md5 ON source_files (drive_md5) WHERE drive_md5 IS NOT NULL;

-- Every place a file was seen (the same content can sit in several folders).
CREATE TABLE source_file_locations (
    id             bigserial PRIMARY KEY,
    source_file_id bigint NOT NULL REFERENCES source_files(id) ON DELETE CASCADE,
    source_kind    text NOT NULL CHECK (source_kind IN ('local', 'nas', 'gdrive')),
    source_uri     text NOT NULL UNIQUE,    -- UNC path / Drive webViewLink / local path
    rel_path       text,                    -- path relative to the scanned root (folder hints)
    mtime          timestamptz,
    last_seen_at   timestamptz NOT NULL DEFAULT now()
);
CREATE INDEX idx_locations_file ON source_file_locations (source_file_id);

-- ---------------------------------------------------------------
-- Exercise bank
-- ---------------------------------------------------------------
CREATE TABLE exams (
    id             bigserial PRIMARY KEY,
    source_file_id bigint NOT NULL UNIQUE REFERENCES source_files(id) ON DELETE CASCADE,
    title          text,
    source_type    text REFERENCES ref_source_type(code),
    school_year    text,               -- e.g. 'תשפ"ה' or '2024-2025'
    bagrut_code    text,
    grade          smallint CHECK (grade BETWEEN 7 AND 12),
    level          text REFERENCES ref_level(code),
    created_at     timestamptz NOT NULL DEFAULT now()
);

CREATE TABLE exercises (
    id                    bigserial PRIMARY KEY,
    exam_id               bigint REFERENCES exams(id) ON DELETE CASCADE,
    source_file_id        bigint NOT NULL REFERENCES source_files(id) ON DELETE CASCADE,
    ordinal               smallint,            -- position within the source file
    source_question_no    text,                -- e.g. '3' from 'שאלה 3'
    source_page           smallint,
    hebrew_latex_text     text NOT NULL,
    plain_text            text,                -- LaTeX stripped; used for trigram search and embeddings
    sub_points            jsonb,               -- e.g. {"א": 8, "ב": 9}
    grade                 smallint CHECK (grade BETWEEN 7 AND 12),
    level                 text REFERENCES ref_level(code),
    bagrut_code           text,
    domain                text REFERENCES ref_domain(code),
    topics                text[] NOT NULL DEFAULT '{}',
    difficulty            smallint CHECK (difficulty BETWEEN 1 AND 3),
    diagram_count         smallint NOT NULL DEFAULT 0,
    status                text NOT NULL DEFAULT 'pending_review'
                          CHECK (status IN ('pending_review', 'approved', 'needs_reextract',
                                            'duplicate', 'rejected')),
    needs_review          boolean NOT NULL DEFAULT false,
    metadata_notes        text,
    review_note           text,
    tags_locked           boolean NOT NULL DEFAULT false,
    near_duplicate_of     bigint REFERENCES exercises(id) ON DELETE SET NULL,
    extraction_method     text CHECK (extraction_method IN ('docx_native', 'vision_gemini', 'vision_claude',
                                                            'vision_ollama', 'manual')),
    extraction_confidence real,
    embedding             vector(1024),
    tsv                   tsvector GENERATED ALWAYS AS (to_tsvector('simple', coalesce(plain_text, ''))) STORED,
    created_at            timestamptz NOT NULL DEFAULT now(),
    updated_at            timestamptz NOT NULL DEFAULT now()
);
CREATE INDEX idx_ex_filters   ON exercises (status, grade, level, domain, bagrut_code);
CREATE INDEX idx_ex_topics    ON exercises USING gin (topics);
CREATE INDEX idx_ex_tsv       ON exercises USING gin (tsv);
CREATE INDEX idx_ex_trgm      ON exercises USING gin (plain_text gin_trgm_ops);
CREATE INDEX idx_ex_embedding ON exercises USING hnsw (embedding vector_cosine_ops);
CREATE INDEX idx_ex_source    ON exercises (source_file_id);

CREATE TABLE diagrams (
    id          bigserial PRIMARY KEY,
    exercise_id bigint NOT NULL REFERENCES exercises(id) ON DELETE CASCADE,
    ordinal     smallint NOT NULL DEFAULT 1,
    file_path   text NOT NULL,
    origin      text NOT NULL CHECK (origin IN ('docx_media', 'crop')),
    source_page smallint,
    bbox        smallint[4],            -- [ymin, xmin, ymax, xmax] 0-1000, for crops
    width_px    integer,
    height_px   integer
);
CREATE INDEX idx_diagrams_ex ON diagrams (exercise_id);

CREATE TABLE exports (
    id               bigserial PRIMARY KEY,
    output_path      text NOT NULL,
    exercise_ids     bigint[] NOT NULL,
    header_info      jsonb NOT NULL DEFAULT '{}',
    options          jsonb NOT NULL DEFAULT '{}',
    failed_equations integer NOT NULL DEFAULT 0,
    created_at       timestamptz NOT NULL DEFAULT now()
);

-- updated_at maintenance
CREATE FUNCTION touch_updated_at() RETURNS trigger LANGUAGE plpgsql AS $$
BEGIN NEW.updated_at := now(); RETURN NEW; END $$;
CREATE TRIGGER trg_source_files_touch BEFORE UPDATE ON source_files
    FOR EACH ROW EXECUTE FUNCTION touch_updated_at();
CREATE TRIGGER trg_exercises_touch BEFORE UPDATE ON exercises
    FOR EACH ROW EXECUTE FUNCTION touch_updated_at();

-- ---------------------------------------------------------------
-- Seed reference data
-- ---------------------------------------------------------------
INSERT INTO ref_level (code, label_he, min_grade, max_grade) VALUES
    ('MS_A',     'הקבצה א''',    7, 9),
    ('MS_B',     'הקבצה ב''',    7, 9),
    ('MS_C',     'הקבצה ג''',    7, 9),
    ('MS_ATUDA', 'עתודה מדעית',  7, 9),
    ('U3',       '3 יח"ל',       10, 12),
    ('U4',       '4 יח"ל',       10, 12),
    ('U5',       '5 יח"ל',       10, 12);

INSERT INTO ref_domain (code, label_he) VALUES
    ('ALG',    'אלגברה'),
    ('WORD',   'בעיות מילוליות'),
    ('FUNC',   'פונקציות'),
    ('GEO',    'גאומטריה'),
    ('ANAGEO', 'גאומטריה אנליטית'),
    ('SPACE',  'גאומטריה במרחב'),
    ('TRIG',   'טריגונומטריה'),
    ('CALC',   'חדו"א'),
    ('SEQ',    'סדרות'),
    ('GROWTH', 'גדילה ודעיכה'),
    ('LP',     'תכנון לינארי'),
    ('PROB',   'הסתברות'),
    ('STAT',   'סטטיסטיקה'),
    ('VEC',    'וקטורים'),
    ('CPLX',   'מספרים מרוכבים');

INSERT INTO ref_source_type (code, label_he) VALUES
    ('EXAM',       'מבחן'),
    ('MOCK',       'מתכונת'),
    ('BAGRUT',     'בגרות'),
    ('WORKSHEET',  'דף עבודה'),
    ('COLLECTION', 'אוסף שאלות'),
    ('TEACHING',   'משאבי הוראה');

-- verified = confirmed by the user; others are seed values to check against the Ministry list.
INSERT INTO ref_bagrut (code, level, verified) VALUES
    ('35183', 'U4', true),
    ('35182', 'U3', false), ('35371', 'U3', false), ('35372', 'U3', false),
    ('35381', 'U3', false), ('35382', 'U3', false),
    ('801', 'U3', false), ('802', 'U3', false), ('803', 'U3', false),
    ('35471', 'U4', false), ('35472', 'U4', false), ('35481', 'U4', false), ('35482', 'U4', false),
    ('804', 'U4', false), ('805', 'U4', false),
    ('35571', 'U5', false), ('35572', 'U5', false), ('35581', 'U5', false), ('35582', 'U5', false),
    ('806', 'U5', false), ('807', 'U5', false);
