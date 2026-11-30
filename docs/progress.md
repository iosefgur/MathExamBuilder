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
- 8 files extracted, 214 exercises, **0 approved**, 19 flagged. These are the test data.
- **Conversion stopped (user):** the 228 queued 371/372 files are outdated. They're set to `skipped_excluded` ("outdated source, excluded by user"), with their priority kept so they can be restored. The queue is empty.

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
