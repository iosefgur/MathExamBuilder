# MathExamBuilder

An exercise bank and exam builder for Israeli high-school mathematics, in Hebrew.

MathExamBuilder takes a teacher's existing exams (Word, PDF, scans), extracts every exercise into a searchable database with curriculum tags, and lets the teacher build a new exam in a few clicks. The output is a right-to-left Hebrew Word document with **native, editable Word equations**.

- **Search** by topic in plain Hebrew ("סכום סדרה חשבונית"), plus filters for grade, level (3/4/5 יח"ל), domain, difficulty, diagrams and more.
- **Build** an exam: pick exercises, reorder them, assign points, add a header.
- **Export** to `.docx`, optionally with an answer key and a shuffled "version B".
- **Runs locally** in Docker. Exams and data stay on your computer.

> The repository contains the code only. No exams, extracted exercises or credentials are included.

---

## How it works

```mermaid
flowchart LR
    A[Exam files<br/>Word / PDF / images] --> B[Ingestion<br/>dedupe, skip rules, tag hints]
    B --> C[Extraction<br/>native Word or page vision<br/>Hebrew + LaTeX]
    C --> D[(PostgreSQL<br/>pgvector + pg_trgm)]
    D --> E[Indexing<br/>curriculum tags, bge-m3 vectors,<br/>near-duplicates]
    E --> F[Review<br/>approve / fix / re-extract]
    F --> G[Hybrid search]
    G --> H[Exam basket]
    H --> I[RTL Word exam<br/>native OMML equations]
```

| Stage | What happens |
|---|---|
| **Ingestion** | Sources: local folders, NAS shares or Google Drive. Duplicates are caught by sha256, Drive md5 and a Word-content fingerprint. Russian versions, formula sheets and PDF twins of Word files are skipped. Folder and file names give grade, level and questionnaire hints. |
| **Extraction** | Word files go through Pandoc (text + images) in one multimodal LLM request. PDFs, images and garbled Word files go page by page through a vision model. Strict "transcribe, don't author" rules, LaTeX validation and repair, questions that continue across pages merged, diagrams cropped. |
| **Indexing** | Tags normalized to a canonical Israeli-curriculum taxonomy. Embeddings with **bge-m3** (Ollama). Near-duplicates flagged only when both the wording *and* the math match. |
| **Review** | A review queue with the source page or Word snippet next to each exercise. Approve, fix, mark as duplicate, or send back for re-extraction. |
| **Search** | SQL filters, then four rankings (vector, trigram, full text, topic tags) merged with reciprocal rank fusion (k=60). |
| **Export** | LaTeX → MathML (latex2mathml) → OMML (`MML2OMML.XSL`). A section that's RTL throughout, indented sub-questions, RTL tables, diagrams, page numbers. A segment that fails to convert is kept as visible LaTeX and reported. |

---

## Web app

A browser UI at `http://localhost:8790`, with Hebrew text and an RTL layout.

- **Search:** results as you type, matched words highlighted, and a relevance bar showing *why* each result matched (meaning, text, words, topic).
- **Filters:** status, domain, grade, level, difficulty, diagrams, solution available, topics and source file. Filters live in the URL, so a search can be bookmarked.
- **Exercise view:** KaTeX-rendered math, diagrams, the source solution and metadata. Each exercise has a link (`#ex=ID`).
- **Exam basket:** drag to reorder, points per question (with an even split and a running total), header fields, options, and a Word export with download links and page previews.
- Light and dark themes, and a mobile layout. No front-end build step: static HTML, CSS and JS served by Starlette.

A step-by-step guide for teachers, in Hebrew, is in [`scripts/deploy/מדריך למורה.md`](scripts/deploy/מדריך%20למורה.md).

---

## Quick start (development)

**Requirements:** Docker Desktop (or Docker Engine with Compose v2). For extraction, a Gemini API key on the free tier (see [Configuration](#configuration)).

```bash
git clone https://github.com/iosefgur/MathExamBuilder.git
cd MathExamBuilder
cp .env.example .env            # then edit HOST_PROJECT_DIR, NAS_* etc.
docker compose up -d --build    # Windows with NAS credentials: scripts/dc.ps1 up -d --build
docker compose exec ollama ollama pull bge-m3
```

Then:
- **Web app:** http://localhost:8790
- **Health check:** `docker compose exec -T mcp python -m mathexam health`
- **Tests:** `docker compose exec -T mcp pytest -q`

### Services (`docker-compose.yml`)

| Service | Role |
|---|---|
| `db` | PostgreSQL 16 with pgvector and pg_trgm, on `127.0.0.1:55432` |
| `ollama` | bge-m3 embeddings |
| `mcp` | The app container. Its main process is the ingestion worker: it applies migrations and resumes the extraction backlog hourly. It also hosts the MCP server. |
| `web` | The web app on `127.0.0.1:8790` |

### Command line

Inside the app container (`docker compose exec -T mcp …`):

```bash
python -m mathexam migrate | health | progress | scan | ingest | extract
python -m mathexam index [--file-id N] [--force]   # vectors, near-duplicates, retagging
python -m mathexam.eval                            # golden-set extraction evaluation
python scripts/mcp_call.py <tool> '<json>'          # call any MCP tool directly
```

---

## Configuration

- **`.env`:** non-secret settings (ports, project path, models). Start from `.env.example`.
- **Secrets** are files in `.secrets/`. They're never committed and never packaged:
  - `gemini_api_key.txt`: the Gemini API key, for extraction.
  - a Google service-account JSON: Drive sources.
  - `nas_docs_viewer.txt`: NAS credentials (`user=` / `pwd=`), read by `scripts/dc.ps1`.
- **Extraction model:** `VISION_PROVIDER=gemini`, with `GEMINI_MODEL` and `GEMINI_FALLBACK_MODELS`. The free tier allows about 20 requests a day per model, so the queue has priorities and resumes automatically within the daily quota.

---

## Claude Code integration

The project is designed to be driven from [Claude Code](https://claude.com/claude-code). `CLAUDE.md` holds the project instructions.

- **MCP server** `hebrew-math-skills` (configured in `.mcp.json`, stdio via `docker compose exec`). Its tool groups:
  - **Ingestion and queue:** `run_ingestion`, `ingestion_status`, `extraction_queue`, `set_priority`.
  - **Extraction:** `extract_file`, `extract_hebrew_math_page`, `crop_diagram_image`, `validate_latex`, `upsert_exercise_db`.
  - **Review:** `list_review_queue`, `get_exercise`, `update_exercise`, `bulk_approve`.
  - **Exam:** `hybrid_exercise_search`, `compile_rtl_word_exam`.
- **Agents** (`.claude/agents/`): `ingestion-watcher`, `curriculum-classifier`, `math-vision-extractor`, `extraction-reviewer`, `exam-architect`, `test-runner`, `deploy-packager`.
- **Skills** (`.claude/skills/`):
  - `ingest-exams` and `build-exam`: the two main workflows.
  - `review-extractions`.
  - `israeli-math-curriculum`: the taxonomy.
  - `hebrew-math-latex`: the text and LaTeX conventions.
- **A guard hook** (`.claude/hooks/guard_secrets.py`) blocks tools from reading the secrets folder.

For example, in Claude Code: *"תכין לי מבחן לכיתה י"א 3 יח"ל בסטטיסטיקה, 4 שאלות"*. The `exam-architect` agent searches, proposes a balanced selection, confirms it with you, and compiles the `.docx`.

---

## Deploying to another computer

`scripts/package.py` builds a self-contained zip (about 15 MB) with the committed code, a database snapshot, the diagrams, install and launch scripts, a Hebrew README and the teacher guide:

```bash
python scripts/package.py                  # standard: the target computer needs internet for the first install
python scripts/package.py --offline        # + Docker images and the bge-m3 model (several GB)
python scripts/package.py --with-sources   # + source files and page images, for review
```

On the target computer:
1. Install Docker Desktop.
2. Unzip the package.
3. Run `powershell -ExecutionPolicy Bypass -File install.ps1` (or `./install.sh`).

The installer restores the database, sets up bge-m3, starts everything and creates a desktop shortcut. After that, use **Start / Stop MathExamBuilder.cmd**. If the app doesn't come up, the launcher prints the container status, the web log and a hint.

The `deploy-packager` agent automates this: it builds the package, scans it for secrets, test-installs it side by side on other ports, and tears the test install down.

---

## Project layout

```
src/mathexam/
  ingest/          sources (local, NAS, Drive), registry, skip rules, hints, jobs, priorities
  extract/         routes (native Word, page vision), prompts, LaTeX checks, normalization
  llm/             Gemini / Ollama vision providers
  db/migrations/   numbered SQL migrations (never edit an applied one)
  index.py         tags, embeddings, near-duplicates
  review.py        review queue and rules
  search.py        hybrid search (RRF)
  docx_builder.py  RTL Word rendering with OMML equations
  exam_compiler.py exam files, answer key, version B, preview
  mcp_server.py    MCP tools
  web/             Starlette API + static RTL UI
scripts/           helpers, package.py, deploy/ (installer, launcher, guides)
tests/             pytest suite + golden extraction set
docs/              PLAN.md (full plan), progress.md (status)
```

---

## Status

| Phase | State |
|---|---|
| 0–3: infrastructure, ingestion, extraction, indexing | Done |
| 4: review tools | Done. Reviewing the extracted exercises is in progress |
| 5: Word exam compiler | Done. Verified in Word 16 and LibreOffice |
| 6: hybrid search | Done |
| 7: hardening (logging, backups, eval in CI) | Planned |
| 8: web app | Done |

See [`docs/progress.md`](docs/progress.md) for current status and open issues, and [`docs/PLAN.md`](docs/PLAN.md) for the full plan.

---

## Notes

- **Language:** exercises are stored as RTL Hebrew with LTR LaTeX in `$...$`. See the `hebrew-math-latex` skill.
- **Fidelity first:** extraction transcribes and never rewrites questions. Unclear text is marked `[לא קריא]` and left for review.
- **`MML2OMML.XSL`** is Microsoft's MathML-to-OMML stylesheet, as shipped with Microsoft Office.
- **License:** not specified yet.
