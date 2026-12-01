-- 009: search keywords (library folder names + exam date) and the exam session date
-- (user request 2026-12-01: "שאלון 173" / "בגרויות 172" are keywords of the documents in them;
--  "מועד הבחינה: קיץ תשפ"ג, 2023" -> season קיץ, year 2023)

ALTER TABLE exams
    ADD COLUMN exam_season text,                         -- קיץ / חורף / אביב / סתיו
    ADD COLUMN exam_moed   text,                         -- א / ב / ג / מיוחד / נבצרים
    ADD COLUMN exam_year   smallint,                     -- civil year of the session
    ADD COLUMN keywords    text[] NOT NULL DEFAULT '{}';

-- The exercise's own source line wins over the document's date (collections mix sessions).
ALTER TABLE exercises
    ADD COLUMN exam_season text,
    ADD COLUMN exam_year   smallint,
    ADD COLUMN keywords    text[] NOT NULL DEFAULT '{}';

CREATE INDEX idx_ex_keywords  ON exercises USING gin (keywords);
CREATE INDEX idx_ex_exam_year ON exercises (exam_year);
