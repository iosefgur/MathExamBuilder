# Hebrew Math Exam Repository & Builder (`hebrew-math-skills`)

You orchestrate an Israeli math exercise bank and exam builder. Talk to the user in **Hebrew** (English is fine for technical topics). Exercises are RTL Hebrew with LTR LaTeX in `$...$`.
- Status, decisions and open issues: [docs/progress.md](docs/progress.md).
- Full plan: [docs/PLAN.md](docs/PLAN.md).

## Architecture
- The `mathexam` package (`src/mathexam/`) runs in Docker Compose with three services:
  - `db`: PostgreSQL 16 + pgvector + pg_trgm, published on localhost:55432.
  - `ollama`: bge-m3.
  - `mcp`: the main process is the ingestion worker, which applies migrations and resumes extraction hourly.
  - `web`: the search and exam-building web app (`python -m mathexam.web`, Starlette plus static RTL UI with KaTeX) on **http://localhost:8790** (`WEB_HOST_PORT`; 8080 is taken on this machine).
- Claude uses the MCP server `hebrew-math-skills` (stdio, via `docker compose exec`).
- **Per-file and per-page loops run in Python, not in the LLM.**
- Extraction uses Gemini (`gemini-3.5-flash`, fallback `gemini-3.8-flash`, free tier about 20 requests/day per model). It's set by `VISION_PROVIDER` in `.env` (`gemini` or `ollama`).

## Running things
- Use `scripts/dc.ps1` (it loads the NAS credentials) for anything that creates or recreates containers or volumes, for example `powershell -ExecutionPolicy Bypass -File scripts/dc.ps1 up -d --build`.
- Inside the app container: `docker compose exec -T mcp <cmd>`.
  - `pytest -q`
  - `python -m mathexam <migrate|health|progress|scan|ingest|extract>`
  - `python -m mathexam.eval` (golden set: `tests/golden/expected.json`)
  - `python scripts/mcp_call.py <tool> '<json>'`
- Progress: `scripts/progress.ps1 [-Follow]`.
- Deployment package: `python scripts/package.py [--offline] [--with-sources]` (host; writes `dist/mathexam-<date>-<commit>.zip`). It contains the code, a DB snapshot, the diagrams, `install.ps1`/`install.sh` and a README (templates in `scripts/deploy/`). Secrets are never packaged, and a scan enforces it. On the target: `install.ps1 [-WebPort] [-DbPort] [-ProjectName] [-ReplaceData] [-NoShortcut]`. Daily use: `Start MathExamBuilder.cmd` or `Stop MathExamBuilder.cmd` (`start.ps1 [-Status|-Stop]`). On failure it prints the status, the web log and a hint.
- Web app: `src/mathexam/web/` (`app.py` API: `/api/meta`, `/api/search`, `/api/exercise/{id}`, `/api/diagram/{id}/{n}`, `/api/compile`, `/api/exports/...`; `static/` UI). Edits to static files are live; Python edits need `docker compose restart web`.
- Paths inside the container:
  - `/mnt/library` is `library\`. `library\nas\` holds the robocopy copies of NAS folders, registered under their NAS addresses.
  - `old_library\` holds retired sources: never mounted or ingested. Their old data is in the DB `math_exams_old` (analysis of recognition problems only) and `data\old\`.
  - `/mnt/nas` is the NAS share, currently offline (`NAS_SOURCE` in `.env`).
  - `/data` holds pages, diagrams, staging and exports.
- Schema changes: add a new numbered file in `src/mathexam/db/migrations/`. Never edit an applied migration.

## Secrets (strict)
- Secrets live only in `.secrets/`: the Drive service-account JSON, `nas_docs_viewer.txt` and `gemini_api_key.txt`.
- Never read, print or paste them. A PreToolUse hook (`.claude/hooks/guard_secrets.py`) blocks this.
- `.env` is non-secret.

## Agents and skills
| Agent | Model | Use for |
|---|---|---|
| `ingestion-watcher` | haiku | Starting and monitoring ingestion |
| `curriculum-classifier` | haiku | Normalizing curriculum tags |
| `math-vision-extractor` | sonnet | Failed or flagged files: re-extraction |
| `extraction-reviewer` | sonnet | Checking and approving exercises |
| `exam-architect` | sonnet | Search, selection and compiling the exam |
| `test-runner` | haiku | Tests and health checks |
| `deploy-packager` | sonnet | Building an install package for another computer, then test-installing it side by side |

Skills:
- `ingest-exams` (Workflow A) and `build-exam` (Workflow B).
- `review-extractions`.
- `israeli-math-curriculum`: taxonomy codes. Always use it for tags and filters.
- `hebrew-math-latex`: text rules. Fidelity first: transcribe, don't author.

## MCP tools
- **System and ingestion:**
  - `health`, `check_file_hash`.
  - `run_ingestion(source, dry_run, retry_failed, extract, priority, wait_seconds)`: `source` is a Drive URL, `library`, `library/nas`, `nas`, or a Windows/UNC path.
  - `ingestion_status`, `list_source_files`.
- **Queue:** `extraction_queue` (backlog and today's quota) and `set_priority(path_pattern, priority, min_pages)`. Lower numbers go first.
- **Extraction:** `extract_file(file_id, route, force)`, `render_doc_to_images`, `extract_hebrew_math_page`, `crop_diagram_image`, `validate_latex`.
- **Indexing:** `upsert_exercise_db` (save a manually transcribed exercise). Vectors, near-duplicates and retagging run automatically; on demand: `python -m mathexam index [--file-id N] [--force]`.
- **Review:** `list_review_queue(status, filter, file_id, job_id)`, `get_exercise(id, include_source)`, `update_exercise(id, fields…, status, review_note, duplicate_of, lock_tags)`, `bulk_approve(job_id|file_id, sample_checked)`. Image paths come back as Windows paths for Read.
- **Exam:** `compile_rtl_word_exam(exercise_ids, header_info, output_path, options)`: RTL .docx with native equations; options `answer_key`, `version_b`, `one_per_page`, `allow_unapproved` (draft), `preview` (page PNGs to Read).
- **Search:** `hybrid_exercise_search(query_text, grade, level, domain, bagrut_code, difficulty, has_diagram, topics, status, source_type, exclude_ids, limit)`: filters, then vector + trigram + full-text + topic rankings fused with RRF (k=60). Defaults to approved; near-duplicates collapse onto their canonical exercise.

## Workflows
- **A, ingesting a folder or URL:** follow the `ingest-exams` skill, or delegate to `ingestion-watcher`.
  - Dry run first, then the real run with a priority.
  - Extraction continues in the background within the quota.
- **B, building an exam** (e.g. *"תכין לי מבחן לכיתה י' 4 יח"ל בנושא פרבולה"*): follow `build-exam`, or delegate to `exam-architect`.
  - Exports go to `/data/exports/exam_{YYYYMMDD_HHMM}.docx`.
  - Return the exact path plus the Windows path `d:\proj\MathExamBuilder\data\exports\...`.

## Domain rules
- Index Hebrew only. Skip Russian versions ("רוסית").
- Questionnaire 183 is 35183, 4 יח"ל. 172 is 35172, 3 יח"ל. 173 is unmapped: flag it, never guess.
- Top-level NAS folder = questionnaire code. `Nushaot` holds formula sheets, not exercises.
- Exercises from scrambled (PDF-to-Word) sources are always flagged for review.
