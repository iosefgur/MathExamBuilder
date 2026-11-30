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
- **Data so far:** 4 files extracted (173 exercises, all pending review). NAS folders 371 + 372 were robocopied to `library\nas` and registered: 232 files are queued.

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
   - Grades are inconsistent for 35371 (null, 10 or 11).
   - Questionnaires 172/173 aren't mapped, and the seed Bagrut codes are unverified.
5. **Minor:**
   - `progress` shows `updated_at` as the extraction time (priority updates also change it).
   - The worker's startup could release a claim that a CLI run currently holds.
   - Each new CLI process spends one request discovering that a model's quota is exhausted.
6. **Security:** the Gemini and Drive service-account keys were pasted in chat. Both need rotating.
7. **Git:** nothing committed yet.

## Next steps
1. **Phase 3 (no quota needed):** bge-m3 search vectors, near-duplicate detection, tag normalization (grade from questionnaire), and `upsert_exercise_db`.
2. **Phase 4:** review tools (`list_review_queue`, `get_exercise`, `update_exercise`, `bulk_approve`), with the `extraction-reviewer` agent.
3. **Phase 5:** RTL Word compiler (OMML via MML2OMML.XSL). Then phase 6: hybrid search and the exam-building flow.
4. **Optional:**
   - Evaluate the flash-lite models as an extra free quota.
   - Build a Claude API provider.
   - Fix the NAS permission.
   - Make the first git commit.
