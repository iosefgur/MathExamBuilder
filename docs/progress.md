# Progress: MathExamBuilder (as of 2026-11-30)

Full plan: [PLAN.md](PLAN.md). Branch `phase-3-indexing`. Phases 5–6 are commits 6de76be and 460528b.

## Completed
- **0, infrastructure:** Docker (Postgres+pgvector, Ollama bge-m3, the `mcp` app container running the ingestion worker), secret-guard hook, agents and skills.
- **1, sources:** local, NAS copies and Drive. Duplicates are caught by sha256, Drive md5 and a Word fingerprint. Russian files, `Nushaot` and PDF twins of Word files are skipped. Folder and file names give tag hints.
- **2, extraction:** Gemini on two routes, native Word and page vision. Fidelity rules, LaTeX validation, diagram crops. Golden set: boundary F1 1.0.
- **3, indexing:** tag normalization (questionnaire → level and grade), bge-m3 vectors, near-duplicates (cosine ≥ 0.95 **and** the same math).
- **4, review tools:** `list_review_queue`, `get_exercise` (with source), `update_exercise` (enforces the rules), `bulk_approve` (Word-native only, after a sample).
- **5, exam compiler:** `compile_rtl_word_exam` makes an RTL .docx with native equations (latex2mathml → MML2OMML.XSL), tables, diagrams, points, answer key, version B, draft, preview. Verified in Word 16 and LibreOffice.
- **6, search:** `hybrid_exercise_search` runs filters, then vector, trigram, full-text and topic rankings, merged with RRF (k=60). Near-duplicates collapse. It warns about topics not in the bank and about no approved matches.
- **8, web app:** `mathexam/web`, compose service `web` at **http://localhost:8790** (port 8080 is taken on this machine).
  - Starlette API plus a static RTL UI with KaTeX. No build step.
  - Keyword search with highlighted words and a match bar.
  - Filters: status, domain, grade, level, difficulty, diagrams, solution, topics, source file. Filters live in the URL, so a search can be shared.
  - Exercise dialog (`#ex=ID` link).
  - Exam basket: drag to reorder, points, header, Word export with download links and page previews.
  - Checked end to end in headless Edge on desktop and mobile.
- **Deployment:** `scripts/package.py` builds a package (standard about 15 MB; `--offline` adds Docker images and bge-m3). Target install: `install.ps1`/`install.sh`. The `deploy-packager` agent builds, scans and test-installs side by side (verified: 214 exercises, hybrid search, Word export with preview, then removed).
- **GitHub:** public repo https://github.com/iosefgur/MathExamBuilder (`main` and `phase-3-indexing`). Before the first push, the history was rewritten to replace local details (NAS IP, NAS name, personal folder path, NAS user name, a teacher's name) with placeholders. The real values stay only in the local `.env`.
- **Tests:** 76 pass.

## Data
- **Fresh bank from `library\` only (2026-12-01, user):** 116 files registered and staged (folders שאלון 173, 371, 372); 9 Russian files and 1 .pptx skipped. Extraction runs in the background within the Gemini quota.
- **Old bank = analysis only:** the previous sources were moved to `old_library\` (never mounted, and excluded by the skip rules). Their data is in the database `math_exams_old` (8 files, 214 exercises), with files under `data\old\` (diagrams, pages, work, staging) and a dump `data\old\math_exams_20261201.dump`. Use it only to analyze recognition problems.
- **Keywords and dates (migration 009):** folder names (e.g. "שאלון 173", "בגרויות 172") and the exam date become `keywords` on exams and exercises. `exam_season` and `exam_year` come from the exercise's own source line, then the document's "מועד הבחינה" line (or the LLM's `exam_date`), then the file name. Search filters: `keywords`, `exam_year`, `exam_season`; the web app has year and keyword facets.
- **Fixed: picture assigned to the previous question** (old bank #28/Q16 showed Q17's chart). Word anchors floating pictures to the question's number line, and Pandoc writes them before the number, so the LLM gave each one to the previous question. `docx_native.attach_leading_images` moves them; the prompt checks that the content matches; an image used by two exercises is flagged. 22 of the 28 library Word files have this pattern.
- **Solution files (migration 010, user):** files named "פתרון"/"פתרונות" are never extracted as exercises (their question text repeats the exam's). Each is linked to the exam in the same folder with the same questionnaire and date (`source_files.solution_for`; all 10 linked), waits until that exam is extracted, then only its solutions are read and attached by question number. Two forms: `solution_short` (final values) and `solution_text` (long: explanation ending with the final values). Both come from the source only; nothing is authored. The result is cached in `source_files.solutions` and re-applied when the exam is re-extracted. A second solution file for an exam whose exercises already have both forms is skipped without using the quota. The answer key shows "תשובה סופית" and then "פתרון מלא" (`answer_key_form`: both | short | long).
- **Large collections go last (user):** priority 900 for multi-exam compilations (names with חוברת (not "חוברת עבודה"), אוסף, "בגרויות … עד", "בגרויות … 2022-2024"): ids 19, 55, 63, 93, 94, 95. An explicit ingestion priority doesn't override it.

## Key decisions
- **Extractor:** Gemini free tier (`3.5-flash`, fallback `3.8-flash`). A local LLM was too slow on this machine. The Claude API stays an option.
- **Tags:** 172 = 35172 (U3), 35371 → grade 11, 35372 → grade 12. 173 isn't mapped.
- **Word output:** RTL paragraphs with `w:bidi`. Never `jc=left/right`. Run properties in schema order. The image needs `libreoffice-math`.
- **Exports:** only approved exercises compile, unless the teacher asks for a draft (the web app makes a draft automatically and says so). Files are never overwritten.
- **Web app:** no Node toolchain. It reuses `search`, `review` and `exam_compiler` directly. It listens on localhost only.

## Active issues
1. **NAS:** access denied (SMB error 5). Workaround: robocopy.
2. **Throughput:** about 20 requests/day per model. This matters again only when new sources are added.
3. **Data errors for review:**
   - #12: the text is stored twice.
   - #66: the table is in reversed order.
   - #79: the "diagram" is a picture of the question text.
   - #171: the diagram crop includes the question text.
   - #9: Hebrew units inside the math.
4. **`mcp` image:** `libreoffice-math` is installed only by hand in the running container (the `web` image has it). Run `dc.ps1 up -d --build mcp`.
5. **Minor:**
   - `progress` shows `updated_at` as the extraction time.
   - The worker's startup can release a CLI claim.
   - Facet counts in the web app are totals; they don't follow the active filters.
6. **Security:** rotate the Gemini key and the Drive service-account key (both were pasted in chat).

## Next steps
1. **Review (Phase 4):**
   - `curriculum-classifier` for the tags.
   - `bulk_approve` on `statistika_371.docx` and `הסתברות 371 מיקוד`.
   - `extraction-reviewer` for the rest.
2. **New sources:** choose the current folders that replace the outdated 371/372 files. Phase 6 "done when" needs LP exercises from them.
3. **Web app next:**
   - A review screen (approve or fix beside the source).
   - Facet counts that follow the active filters.
4. **Phase 7:** logging, backup script, golden set in CI.
