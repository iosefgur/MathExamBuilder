-- 010: solutions in two forms, and solution files linked to their exam (user request 2026-12-01)
--   solution_short = final values only ("א. $x=3$  ב. 0.25")
--   solution_text  = the long form: the worked explanation ending with the final values
-- A solution file ("... פתרון.pdf") is not extracted as exercises (its question text repeats the exam's);
-- its solutions are attached to the exam's exercises by question number.

ALTER TABLE exercises ADD COLUMN solution_short text;
COMMENT ON COLUMN exercises.solution_text IS 'long solution: explanation + final values (from the source)';
COMMENT ON COLUMN exercises.solution_short IS 'short solution: final values only';

ALTER TABLE source_files
    ADD COLUMN solution_for bigint REFERENCES source_files(id) ON DELETE SET NULL,  -- the exam this file solves
    ADD COLUMN solutions    jsonb;   -- cached result of a solution file: [{question_no, short, long}], re-applied
                                     -- when the exam is extracted again
CREATE INDEX idx_source_files_solution_for ON source_files (solution_for) WHERE solution_for IS NOT NULL;
