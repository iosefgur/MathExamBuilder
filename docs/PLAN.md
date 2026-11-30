# MathExamBuilder — Implementation Plan

Decisions:
- Vision: swappable provider, Gemini 2.5 Flash by default.
- Interface: MCP server first, web UI later.
- Deployment: Docker Compose on this Windows PC.
- Word math: latex2mathml + MML2OMML.XSL.
- Search vectors: bge-m3 through Ollama.

## Environment check (2026-11-29)
| Item | Status |
|---|---|
| Docker Desktop | ✅ 29.9.3, running |
| Python | ✅ 3.12.10 (host). The app itself runs in Docker. |
| Node | ✅ for the later web UI |
| Google Drive service account | ✅ reads `ExamsLibrary` (5 files: 4 Google Docs, 1 .docx) |
| Gemini API key | ⏳ not checked yet (the `AQ.` key may be a new-format AI Studio key) |
| NAS share | ✅ `\\MY-NAS\projects\<folder>/Docs by Sheelon` (reachable from Windows) |
| LibreOffice / Pandoc / Ollama | run in Docker (not needed on the host) |

**What the Drive files tell us:** the actual sources are mostly Word or Google Docs, not scans. So the **native DOCX route is the main one**: Pandoc converts OMML to LaTeX, and images come straight out of `word/media`. The vision model handles PDFs, photos, and equations embedded as pictures.
Two Google Docs have the same name ("מתכונת 1 - שאלון 371"), which makes a natural test for duplicate detection.

### NAS inventory (`Docs by Sheelon`)
2,100 files, 1.8 GB, 255 folders:

| Type | Count | How it's handled |
|---|---|---|
| .docx | 1,254 | Native route (Pandoc) |
| .doc | 190 | LibreOffice converts to .docx, then the native route |
| .pdf | 622 | **82 have a Word file with the same name next to them, so they're skipped.** About 540 go through the vision model. |
| .jpg / .jfif | 23 | Vision model |
| .rtf | 2 | LibreOffice converts to .docx |
| .pptx, .xlsx, .db | 9 | Skipped in v1 (Thumbs.db is ignored) |

**Folder layout:**
- Top-level folders are questionnaire codes: `173`, `371`, `372`, `801`, `802`, `803`. These are strong `bagrut_code` hints, all for 3 יח"ל.
- There are yearly folders from `mivhanim_2011_2012` to `mivhanim_2026-2027`, which give the year as a hint.
- `בחינות הבגרות בתכ_ל החדשה` holds real Bagrut exams (source_type BAGRUT).
- `רוזיטה  3 יחל החדש` is a U3 collection.
- `Nushaot` is formula sheets: excluded from exercises, but stored as a reference.

**What this means for the design:**
1. **Access from Docker:** containers can't see `\\MY-NAS` paths. In `docker-compose.yml`, add a **CIFS volume mounted read-only** at `/mnt/nas`, using `NAS_USER` and `NAS_PASS` from `.env`. Paths are stored as the original UNC address, so they still make sense on Windows.
2. **Language:** Russian translations (`... רוסית`, or mostly Cyrillic text) are **skipped**, with `status = skipped_language` in the registry. Only Hebrew is indexed.
3. **Duplicates:** 113 file names appear in more than one folder. Identical copies are caught by sha256. Different versions of the same exam are caught by the near-duplicate check on exercises.
4. **Gemini budget:** about 540 PDFs, roughly 2,000–3,000 pages. On the free tier that's **several days** of quota. Run the native route first (1,450 Word files, fast and almost free), then work through the PDF backlog with a daily cap (`VISION_DAILY_LIMIT`). The ingestion can be resumed, so this is safe.
5. **Questionnaire codes:** `183` → 35183, 4 יח"ל (confirmed). `173` isn't mapped yet; until it is, those exercises are flagged `needs_review`.

---

## Agents and models (Claude Code subagents, `.claude/agents/`)
| Agent | Model | Why this is the minimum |
|---|---|---|
| `ingestion-watcher` | **haiku** | Only starts a job, checks its status and reports. The pipeline does the work. |
| `curriculum-classifier` | **haiku** | Maps values to a fixed list of codes provided by a skill. Flags anything it's unsure about instead of reasoning it out. |
| `test-runner` (dev) | **haiku** | Runs commands and condenses the output. |
| `math-vision-extractor` | **sonnet** | Has to read Hebrew and math from images and judge diagram boxes. Only handles the hard cases the pipeline failed on. |
| `extraction-reviewer` | **sonnet** | Checks mathematical accuracy against the source and inspects diagrams. |
| `exam-architect` | **sonnet** | Hebrew conversation with the teacher, choosing a balanced set, checking the points add up. |
| Main session (orchestrator) | sonnet day to day, **opus only for build phases 2 and 5** | Phases 2 and 5 are the hard parts: the segmentation prompt and RTL with OMML. |

The design principle: **loops run in Python, not in the LLM.** Per-page and per-exercise work happens in the pipeline, which calls Gemini or bge-m3 directly. Claude agents start jobs and handle exceptions, so token use stays small and the cheap models are enough.

## Skills (`.claude/skills/`)
| Skill | Kind | Preloaded by |
|---|---|---|
| `israeli-math-curriculum` | reference: taxonomy codes and normalization | classifier, extractor, reviewer, architect, ingestion |
| `hebrew-math-latex` | reference: text and LaTeX conventions | extractor, reviewer |
| `ingest-exams` | procedure: Workflow A | ingestion-watcher |
| `review-extractions` | procedure: QA and approval | extraction-reviewer |
| `build-exam` | procedure: Workflow B | exam-architect |

## Claude Code 2.x features used
- **Subagents** with a `model:` per agent and `skills:` loaded in advance. Their `tools:` lists only the MCP tools each one needs.
- **Agent Skills**, as `SKILL.md` files that load when needed.
- **Project MCP server** in `.mcp.json`. It runs `docker compose exec -T mcp python -m mathexam.mcp_server` over stdio.
- **Hooks** in `.claude/settings.json`:
  - A `PreToolUse` guard blocks Read/Bash on `config/*.json`, `.env` and `gen-lang-client-*.json`.
  - A `PostToolUse` step runs `ruff format` on edited `.py` files.
- **Permissions allowlist** for `mcp__hebrew-math-skills__*` read-only tools. Ask before `run_ingestion` and `compile`.
- **Background tasks**: ingestion runs as a server-side job, and the agent checks `ingestion_status`.
- **Checkpoints / rewind** while developing. **Worktrees** for building the web UI (phase 8) alongside the main work.
- **Plugin packaging** (phase 9): agents, skills, hooks and the MCP config bundled as one installable plugin for other teachers.

---

## Step-by-step build

### Phase 0: Base setup  *(main session: sonnet)*: ✅ done, apart from the NAS mount
Notes from the build (2026-11-29):
- The host already uses ports 5432 and 5433 (a WSL PostgreSQL), so our database is published on **localhost:55432**.
- `mcp` SDK 2.x renamed FastMCP, so it's pinned to `mcp<2` (1.30.0). Migrating to v2 is a separate task for later.
- **NAS:** the `<nas-user>` login gets *access denied* (Windows error 5 / CIFS EACCES on SMB 2.1–3.1.1), so the account isn't allowed to read the `projects` share. Until that's fixed, `.env` has `NAS_SOURCE=./data/nas_offline`. Checks: `scripts/test_nas_login.ps1` and `scripts/test_nas_mount.ps1`.
1. `git init`, `.gitignore` (done), a `.env.example`, and a `pyproject.toml` with package `mathexam/`.
2. `docker-compose.yml` with these services:
   - `db`: pgvector/pgvector:pg16, with a volume.
   - `ollama`: runs `ollama pull bge-m3` the first time.
   - `mcp`: python:3.12-slim with pandoc, libreoffice-writer, Hebrew fonts (Culmus) and MML2OMML.XSL. Mounts `./data` and `./config` read-only.
3. Database migrations (`migrations/001_init.sql`):
   - `source_files`: sha256, drive_md5, source_uri, folder_hint, status, error, job_id.
   - `exams`: source_type, year, bagrut_code.
   - `exercises`: text, codes (CHECK or FK to lookup tables), topics[], difficulty, sub_points, status, near_duplicate_of, tags_locked, embedding vector(1024), tsv/trigram index.
   - `diagrams`: one exercise can have several.
   - `exports`.
4. `.claude/settings.json` (hooks and permissions) and `.mcp.json`. Update the tool list in CLAUDE.md.

**Done when:** `docker compose up -d` gives healthy db, ollama and mcp; the migrations apply; `test-runner` reports green.

### Phase 1: Sources and file registry  *(sonnet)*: ✅ done (2026-11-29), NAS path not yet run live
Built:
- `src/mathexam/ingest/`: sources (local, NAS, Drive), rules, hints, registry, convert, pipeline, jobs.
- Migrations 002 (Drive id/version, job options) and 003 (Word content fingerprint).
- A worker process as the container's main command. MCP tools `run_ingestion` / `ingestion_status` / `list_source_files`.

Results:
- library: 5 scanned, 3 new, 2 PDF twins skipped.
- Drive: 5 scanned, 4 new, 1 duplicate (the two "מתכונת 1" exports are byte-different but have the same content).
- 7 unique files staged. Re-runs come back as `known` in under a second.
- 35 tests pass.

Lessons:
- Google Docs exports aren't byte-stable, so Word files also get a fingerprint: the hash of `word/document.xml`.
- Skipped files are counted with samples in the job report, but not registered.

Original plan:
- `sources/local.py`: local and NAS (`\\server\share`, mapped drives), hashing files in chunks.
- `sources/gdrive.py`: paging, Shared Drives, Google Docs **exported as .docx**, using `md5Checksum` to skip duplicates before downloading.
- `registry.py`: status flow `new → staged → extracted → indexed | failed`, so runs can resume.
- CLI: `mathexam scan <source> --dry-run`.

**Done when:** the dry run on ExamsLibrary shows 5 files and the duplicate pair; running it again is a no-op.

### Phase 2: Extraction  *(opus, the hardest part)*: 🟡 built, 4 of 7 files extracted (2026-11-29)
Built:
- `src/mathexam/extract/`: docx_native, images, prompts, schema, latex, fixups, normalize, run.
- `src/mathexam/llm/`: provider interface and Gemini.
- Migration 004. CLI `mathexam extract`. Golden-set evaluation `python -m mathexam.eval`.
- MCP tools `extract_file`, `render_doc_to_images`, `extract_hebrew_math_page`, `crop_diagram_image`, `validate_latex`.

Routes:
- **Native:** Pandoc text plus all the document's images in one multimodal request, about 10K characters per request.
- **Page vision:** 3 pages per request. Used for PDFs, images, and Word files whose text is garbled (a garble score above 1.0: PDF-to-Word conversions). For garbled Word files, the text layer is sent along to anchor the wording.

Findings:
1. **Fidelity:** on a degraded source the model "repaired" a question to fit the answer key. Fixed with a strict transcribe-don't-author rule, the text layer, and `needs_review` for every degraded source.
2. **Escapes:** the model sometimes writes `\frac` unescaped in JSON, giving a form feed plus "rac". Repaired in `fixups.py`.
3. **Truncation:** dense collections overflow the output limit. Now the chunk is split or pages go one at a time, instead of retrying the same request.
4. **OCR year confusions:** ו/ג (תשפ"ו read as תשפ"ג). Source lines are made consistent for single-exam documents using the file's year hint.
5. **Split questions:** a question crossing a page batch is merged when its question number repeats in the next batch.
6. **⚠️ Free-tier quota:** `gemini-3.5-flash` allows only about 20 requests per day. `gemini-2.5-flash` is closed to new users, and `3.8-flash` is often overloaded (503). Measured cost: about 13K input and 6.5K output tokens per request, roughly 1.8K input and 0.85K output tokens per exercise.

Results so far: [6] 6/6, [2] 77 exercises (section-1 anchors 10/10), [1] 72, [3] Bagrut 7 (before the split-question fix), [4] 11/11 screenshot questions. Golden boundary F1 1.0 (27/27 anchors) and LaTeX validity 100% on the extracted files.

Quota strategy (user decision, 2026-11-29): free tier, selected folders first.
- **Queue:** priority per source or path (`run_ingestion(priority=)`, `set_priority`), scoped extraction per job, and claims (`extracting`) so a file is never processed twice.
- **Background:** the worker resumes the backlog hourly. 503 overload puts the file back in the queue. When one model's daily quota runs out, the next model is used.
- **Batch 1 = NAS 371 + 372:** robocopied to `library\nas` and registered under their NAS addresses. 214 files at priority 10 (about 760 requests); 15 compilations of 40+ pages at priority 90.
- **Local LLM benchmark (qwen3:8b on CPU):** 8/8 boundaries but 0/8 answers separated, and 57 minutes per 3K characters. Not viable for extraction on this PC.
- **Rule-based splitter:** gated; it rejected all 3 test files (numbering gaps, screenshot questions).

Original plan:
- `extract/docx_native.py`: Pandoc converts docx to Markdown (`$…$` math) plus a media folder. Then the LLM is called on **text only** to split it into exercises and tag them, which is cheaper than vision. Images are linked to the exercise they belong to.
- `extract/vision.py`: PDFs and images rendered at 200 DPI. Uses the `VisionProvider` interface (`GeminiProvider` by default, `ClaudeProvider`, `OllamaProvider`). Each provider converts its own bbox format to 0–1000 (Qwen gives pixels).
- Output is validated with Pydantic, with up to 2 retries when the JSON is invalid. Free-tier rate limiting with a token bucket and backoff on 429.
- `validate_latex` (latex2mathml). Folder and file name hints are added to the prompt.

**Done when:** a golden set of the 5 Drive files is hand-checked; boundary F1 ≥ 0.9 and LaTeX validity ≥ 95%.

### Phase 3: Tagging, search vectors, storage  *(sonnet)*
- Normalize everything to the taxonomy codes (the `israeli-math-curriculum` rules, in code). Questionnaire codes fill in the level.
- bge-m3 vector built from the Hebrew text without LaTeX, plus topics. Near-duplicate check at cosine ≥ 0.95, which sets `near_duplicate_of`.
- Background `run_ingestion` job and the `ingestion_status` tool.

**Done when:** the full ExamsLibrary is ingested, `ingestion-watcher` (haiku) gives a correct Hebrew summary, and the duplicate Google Doc is caught.

### Phase 4: Review loop  *(sonnet)*
- MCP tools: `list_review_queue`, `get_exercise(include_source)`, `update_exercise` (rebuilds the vector), `bulk_approve`.
- Try out `extraction-reviewer` and `curriculum-classifier` on the ingested set.

**Done when:** every ingested exercise ends up approved, duplicate, or needs_reextract.

### Phase 5: Exam compiler  *(opus)*
- `docx_builder.py`:
  - An RTL template (Normal style with bidi, David/Arial fonts), plus header table, instructions, and points per question and per sub-question.
  - Equations: LaTeX → MathML → OMML through the XSL, with the compiled XSLT cached. Diagrams embedded at their original resolution.
  - A footer with page numbers. Optional answer key and version B (questions shuffled).
  - The output reports how many equations failed to convert.
- Checks: open the file in LibreOffice in Docker and convert it to PDF, render page 1 to PNG, then look at it.

**Done when:** a 5-question exam opens cleanly in Word and LibreOffice, equations are editable, and the Hebrew reads correctly.

### Phase 6: Search and the full MCP surface  *(sonnet)*
- `hybrid_exercise_search`: SQL filters, then trigram/full-text ranking, then vector ranking, merged with RRF (k=60). Defaults to `status='approved'`.
- Run Workflow B end to end through `exam-architect`.

**Done when:** "תכין לי מבחן לכיתה יב 3 יח"ל בתכנון לינארי וראייה מרחבית" produces a .docx built from the right exercises.

### Phase 7: Hardening  *(haiku test-runner + sonnet fixes)*
- pytest unit tests (normalization, bbox mapping, LaTeX splitting, RTL XML), golden-set evaluation in CI with `make eval`, logging, and a backup script (`pg_dump` plus `data/`).

### Phase 8 (later): Web UI  *(sonnet, in a worktree)*
- FastAPI over the same `mathexam` package. React with `dir="rtl"` and KaTeX: search page, selection cart with drag-to-reorder, review queue showing the source side by side.

### Phase 9 (optional): Package as a plugin
- `.claude-plugin/`: agents, skills, hooks and the MCP config, so other teachers can install it in one step.

---

## Open items before phase 0
1. Gemini API key (create a new one, or confirm the `AQ.` key). It goes **in `.env`, not in chat**.
2. Rotate the service-account key (it was pasted in chat). Delete the copy in the project root.
3. ✅ NAS credentials are in `.env/nas_docs_viewer.txt` (`user=`, `pwd=`). **But `.env` is a folder**, and Docker Compose needs `.env` to be a file. Phase 0 renames the folder to `secrets/` and creates a real `.env` file that points to it (needs approval).
4. ✅ 183 = 4 יח"ל. ✅ Russian is skipped. ⏳ 173 is still unknown.
