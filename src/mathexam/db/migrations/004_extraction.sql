-- 004: fields produced by extraction, plus LLM request accounting (free-tier budget)

ALTER TABLE exercises
    ADD COLUMN source_ref      text,                      -- e.g. 'בגרות קיץ תשפ"ד, מועד א'''
    ADD COLUMN solution_text   text,                      -- answers / solution, if the source had them
    ADD COLUMN total_points    smallint,
    ADD COLUMN extraction_meta jsonb NOT NULL DEFAULT '{}';  -- route, model, chunk/pages, invalid LaTeX, notes

COMMENT ON COLUMN exercises.sub_points IS 'list of {"label": "א", "points": 8}';

ALTER TABLE diagrams
    ADD COLUMN kind text NOT NULL DEFAULT 'diagram'
        CHECK (kind IN ('diagram', 'graph', 'table', 'question_image', 'other'));

ALTER TABLE exams ADD COLUMN extraction_meta jsonb NOT NULL DEFAULT '{}';

CREATE TABLE llm_usage (
    day           date   NOT NULL,     -- in the provider's quota time zone (Gemini: America/Los_Angeles)
    provider      text   NOT NULL,
    model         text   NOT NULL,
    requests      integer NOT NULL DEFAULT 0,
    input_tokens  bigint  NOT NULL DEFAULT 0,
    output_tokens bigint  NOT NULL DEFAULT 0,
    PRIMARY KEY (day, provider, model)
);
