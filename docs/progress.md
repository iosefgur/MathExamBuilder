# Progress: MathExamBuilder (as of 2026-11-30)

Detailed plan and per-phase notes: [PLAN.md](PLAN.md).

## Completed
- **Phase 0, infrastructure:**
  - Docker Compose with PostgreSQL 16 (pgvector, pg_trgm) on localhost:55432, Ollama with bge-m3, and the `mcp` app container.
  - The app container's main process is the ingestion worker. It applies migrations at start and resumes the extraction backlog hourly.
  - A secret-guard hook, an MCP server, agents and skills. 49 tests pass.
- **Phase 1, sources and registry:**
  - Sources: local, NAS and Google Drive (Google Docs exported as .docx).
  - Duplicates are found by sha256, Drive md5, and a Word fingerprint (hash of `word/document.xml`).
  - Skip rules: Russian, `Nushaot`, PDF twins of Word files, system and unsupported files. Hints are taken from folder and file names.
- **Phase 2, extraction:**
  - **Native route:** Pandoc text plus images, as one multimodal Gemini request.
  - **Page-vision route:** used for PDFs, images and garbled Word files.
  - Strict fidelity rules, LaTeX repair and validation, answer matching, merging questions split across pages, consistent source lines, diagram crops.
  - Golden-set evaluation: boundary F1 1.0 (27/27 anchors), LaTeX validity 100%.
- **Extraction queue:**
  - Priorities and per-job scoping. A file is claimed while it's extracted, so it's never processed twice.
  - Model fallback when a daily quota runs out. Temporary 503 overload puts the file back in the queue.
  - Monitoring: `scripts/progress.ps1 [-Follow]` and the `extraction_queue` MCP tool.
- **Phase 3, indexing (2026-11-30):** `mathexam/index.py`, migration 006, `python -m mathexam index`.
  - Tag normalization re-applies the curriculum rules to stored rows (skips `tags_locked`). A questionnaire sets the level, and `ref_bagrut.typical_grade` sets the grade (35371→11, 35372→12, user decision; it overrides the LLM's guess). Grade/level mismatches are flagged.
  - bge-m3 vectors from the Hebrew text without LaTeX plus domain and topics (LaTeX kept when the prose is under 40 characters). A trigger clears the vector when text, topics or domain change.
  - Near-duplicates: cosine ≥ 0.95 **and** the same math (formula similarity and number overlap ≥ 0.85), so variants with other numbers aren't flagged. Sets `near_duplicate_of` (canonical = approved or older), `near_duplicate_score` and a review note. The status is left to the reviewer.
  - Runs automatically after each extraction and on the worker's hourly pass (backfill).
  - MCP `upsert_exercise_db` for the vision-extractor agent: normalizes, validates LaTeX, saves diagrams, sets pending_review, indexes.
  - First run: 173 embedded, 29 retagged, 2 near-duplicates (#163 = #162, the split Q1 of Bagrut file [3]; #164 = #143, the same Bagrut question in the מיקוד file).
- **Phase 4, review tools (2026-11-30):** `mathexam/review.py`, migration 007 (`reviewed_at`), 4 MCP tools.
  - `list_review_queue` with filters: flagged, clean, near_duplicates, invalid_latex, with_diagrams, missing_or_invalid_tags.
  - `get_exercise(include_source)`: DOCX paragraphs matched to the exercise (native route) or the page images it came from (vision route), as Windows paths.
  - `update_exercise` enforces the rules: approval needs valid LaTeX + domain; reextract/reject need a note; tags validated against the taxonomy; reviewer tags are locked (classifier uses `lock_tags=false`); text edits rebuild the vector.
  - `bulk_approve`: unflagged, valid, non-duplicate Word-native exercises only, after a 1-in-10 sample (first call is a dry run).
  - Current queue: 173 pending, 20 flagged, 11 with missing/invalid tags, 2 near-duplicates, 85 with diagrams.
- **Phase 5, exam compiler (2026-11-30):** `mathexam/docx_builder.py` (pure rendering), `mathexam/exam_compiler.py` (DB, files, `exports` row), MCP `compile_rtl_word_exam`.
  - RTL throughout: `w:bidi` on the section and every paragraph, `w:rtl` runs, David font, Hebrew language. It never uses `jc=left/right`, because their meaning flips in bidi paragraphs. Run properties are written in schema order, which Word requires.
  - LaTeX → latex2mathml → MML2OMML.XSL (compiled once) → native `m:oMath`. A failed segment is written as plain LaTeX and counted. `\$` is a literal dollar sign.
  - Sub-questions are indented from the right, with nested `(1)` further in. Sub-points are appended (from the request, or stored ones when they add up to the question's points). Markdown tables become RTL tables (`bidiVisual`). Diagrams go after the stem, at most 15×11 cm. Footer: "עמוד X מתוך Y".
  - Options: answer key (`_answers.docx`, from `solution_text`), version B (`_B.docx`, shuffled), one per page, draft with unapproved exercises, preview (LibreOffice → PNG). Never overwrites; adds `_2`.
  - Verified: a 5-question exam (152 equations, 0 failed) opens in Word 16 with native OMaths and RTL reading order, and renders correctly in Word's PDF and in LibreOffice. **The image needs `libreoffice-math`** (added to the Dockerfile); without it, LibreOffice silently drops the equations.
  - Data problems the test exposed (for review): #12's text is stored twice; #66's table is in visual left-to-right order, so it comes out reversed; #79's "diagram" is an image of the question text, and its table cells are empty; Hebrew units inside math, e.g. #9 `\text{ס"מ } 68`.
- **Phase 6, search (2026-11-30):** `mathexam/search.py`, MCP `hybrid_exercise_search`.
  - Hard filters (grade, including ז–יב; level, domain, questionnaire, difficulty as lists; diagrams; source type; exclusions; status, approved by default).
  - Rankings merged with RRF (k=60), each over the filtered rows (up to 100 candidates):
    - bge-m3 vector (pgvector iterative HNSW scan);
    - mean per-word `word_similarity`, which copes with Hebrew prefixes;
    - full text (`simple`, any word);
    - topic tags.
  - Near-duplicates are hidden behind their canonical exercise. Results show cosine `similarity` and `matched_by`. Warnings: the query words appear nowhere (the topic isn't in the bank), or no approved exercise passes the filters. Without Ollama it falls back to lexical ranking.
  - End-to-end draft of the target request "כיתה יב 3 יח"ל תכנון לינארי וראייה מרחבית": 11 space-geometry hits, **no linear programming in the bank yet**. Compiled 171/176/174/177 at 25 points each, with an answer key. The preview is correct.
  - **Phase 6 "done when" is still open:** it needs approved exercises (Phase 4 review) and the 372 linear-programming files (in the extraction queue).
  - Data: #171's diagram crop also includes the question text.
- **Data so far:** 4 files extracted (173 exercises, all pending review, all indexed). NAS folders 371 + 372 were robocopied to `library\nas` and registered: 232 files are queued.

## Key decisions
- Gemini free tier as the extractor, with `gemini-3.5-flash` and fallback `gemini-3.8-flash`.
  - **Local LLM rejected** after a benchmark: qwen3:8b on the CPU took 57 minutes per 3K characters. The GTX 1050 has too little free VRAM.
  - **Claude API** stays an option (about $3–125 for the 371/372 batch depending on the model). Not adopted yet.
- **Selected folders first:**
  - Priority 10 for 371/372 exams and worksheets.
  - Priority 90 for compilations of 40 pages or more, which mostly repeat the individual exams.
- The rule-based splitter is kept only as a gated first attempt. It rejected all 3 real test files.
- Copied NAS files are registered under their NAS addresses, so the real share will recognize them later.

## Active issues
1. **NAS access denied** for `<nas-user>` (SMB error 5). Docker can't mount the share; robocopy copies are the workaround.
2. **Throughput:** about 20 requests/day per model. `gemini-3.8-flash` often returns 503, so priority 10 needs roughly 3–6 weeks.
3. **Bagrut file [3]:** its old exercises have a split Q1 and a wrong year. It's requeued at priority 5 for re-extraction.
4. **Tags:**
   - 172 = 35172, U3 (user, 2026-11-30; migration 008). 173 isn't mapped, and the other seed Bagrut codes are unverified.
   - 35172 and 35381 have no typical grade, so their grades stay as extracted.
5. **Minor:**
   - `progress` shows `updated_at` as the extraction time (priority updates also change it).
   - The worker's startup could release a claim that a CLI run currently holds.
   - Each new CLI process spends one request discovering that a model's quota is exhausted.
6. **Security:** the Gemini and Drive service-account keys were pasted in chat. Both need rotating.

## Next steps
1. **Phase 3 "done when"** depends on quota: the full library ingested, then an `ingestion-watcher` summary check.
2. **Phase 4 "done when":** run `curriculum-classifier` and `extraction-reviewer` over the 173 pending exercises until each is approved, duplicate or needs_reextract.
3. **Phase 6 "done when":** after the review and the LP extraction, run the target request through `exam-architect`. Restart the MCP session in Claude Code to load the new tools (`compile_rtl_word_exam`, `hybrid_exercise_search`).
4. **Phase 7:** hardening (logging, backup script, eval in CI).
5. **Optional:**
   - Evaluate the flash-lite models as an extra free quota.
   - Build a Claude API provider.
   - Fix the NAS permission.
