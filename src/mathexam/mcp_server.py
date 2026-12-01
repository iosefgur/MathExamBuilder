"""MCP server `hebrew-math-skills` (stdio).

Started by Claude Code via .mcp.json:
    docker compose exec -T mcp python -m mathexam.mcp_server
Tools are added phase by phase; see docs/PLAN.md.
"""

from __future__ import annotations

import logging

from mcp.server.fastmcp import FastMCP

from mathexam.db import connect

mcp = FastMCP("hebrew-math-skills", log_level="WARNING")
logging.getLogger("httpx").setLevel(logging.WARNING)  # keep per-request logs out of the MCP session


def _job_view(job: dict | None) -> dict | None:
    """A compact job record for agents: counts plus a few samples."""
    if job is None:
        return None
    stats = job.get("stats") or {}
    return {
        "job_id": job["id"], "status": job["status"], "source": job["source_uri"],
        "source_kind": job["source_kind"], "dry_run": job["dry_run"], "options": job["options"],
        "error": job["error"], "created_at": job["created_at"], "finished_at": job["finished_at"],
        "elapsed_sec": stats.get("elapsed_sec"), "phase": stats.get("phase"), "counts": stats.get("counts", {}),
        "samples": stats.get("samples", {}), "extraction": stats.get("extraction"),
    }


# ------------------------------------------------------------------ phase 0
@mcp.tool()
def health() -> dict:
    """Report system status: database and migrations, embedding model, NAS mount, local library,
    pandoc/LibreOffice, and whether credentials are present (never their contents)."""
    from mathexam.health import health as _health
    return _health()


@mcp.tool()
def check_file_hash(sha256: str) -> dict:
    """Check whether a file (by SHA-256) is already registered. Returns its status and the locations it was seen at."""
    with connect() as conn:
        row = conn.execute(
            "SELECT id, status, file_name FROM source_files WHERE sha256 = %s", (sha256.lower(),)
        ).fetchone()
        if not row:
            return {"known": False}
        locs = [r["source_uri"] for r in conn.execute(
            "SELECT source_uri FROM source_file_locations WHERE source_file_id = %s", (row["id"],))]
    return {"known": True, **row, "locations": locs}


# ------------------------------------------------------------------ phase 1
@mcp.tool()
def run_ingestion(source: str, dry_run: bool = False, retry_failed: bool = False, extract: bool = True,
                  priority: int | None = None, wait_seconds: int = 30) -> dict:
    """Queue an ingestion job for a source and wait up to `wait_seconds` for it to finish.

    source: a Google Drive folder URL, 'library' (the local samples folder), 'nas' (the NAS exam library),
            a Windows path under the project's library folder, or a UNC path under \\\\MY-NAS\\projects.
    dry_run: count only (new / duplicate / known / skipped by reason) and change nothing. Always do this first.
    retry_failed: also re-stage files that failed before.
    extract: after registering/staging, extract exercises from this source's staged files (uses the LLM budget).
    priority: extraction priority for this source's files (lower = sooner; default 100). The worker spends
              leftover daily quota on the backlog by priority about once an hour.
    Returns the job with counts and samples. If status is still 'queued' or 'running', poll
    ingestion_status(job_id) later. Don't poll in a tight loop.
    """
    from mathexam.ingest import jobs
    job = jobs.enqueue(source, dry_run=dry_run, retry_failed=retry_failed, extract=extract, priority=priority)
    return _job_view(jobs.wait(job["id"], max(0, min(wait_seconds, 120))))


@mcp.tool()
def ingestion_status(job_id: int | None = None) -> dict:
    """Status, counts and samples for one ingestion job, or the 5 most recent jobs if job_id is omitted."""
    from mathexam.ingest import jobs
    if job_id is not None:
        return _job_view(jobs.get(job_id)) or {"error": f"job {job_id} not found"}
    return {"jobs": [_job_view(j) for j in jobs.recent(5)]}


@mcp.tool()
def list_source_files(status: str | None = None, path_contains: str | None = None, limit: int = 50) -> dict:
    """List registered source files with their status, hints and locations.

    status: new | staged | extracted | indexed | failed (optional filter)
    path_contains: substring of a location path or Drive link (optional, case-insensitive)
    """
    limit = max(1, min(limit, 200))
    where, params = ["true"], []
    if status:
        where.append("f.status = %s")
        params.append(status)
    if path_contains:
        where.append("EXISTS (SELECT 1 FROM source_file_locations x WHERE x.source_file_id = f.id"
                     " AND (x.source_uri ILIKE %s OR x.rel_path ILIKE %s))")
        params += [f"%{path_contains}%"] * 2
    sql = f"""
        SELECT f.id, f.file_name, f.file_ext, f.status, f.error, f.hints, f.size_bytes,
               array_agg(l.source_uri ORDER BY l.id) AS locations
          FROM source_files f JOIN source_file_locations l ON l.source_file_id = f.id
         WHERE {' AND '.join(where)}
         GROUP BY f.id ORDER BY f.id LIMIT %s"""
    with connect() as conn:
        rows = conn.execute(sql, (*params, limit)).fetchall()
        totals = {r["status"]: r["n"] for r in conn.execute(
            "SELECT status, count(*) AS n FROM source_files GROUP BY status")}
    return {"totals_by_status": totals, "files": rows}


# ------------------------------------------------------------------ phase 2
@mcp.tool()
def extraction_queue() -> dict:
    """The extraction backlog and today's LLM quota use: files by status, staged files by priority (with an
    estimated request count), requests used today per model, and models whose daily quota is exhausted."""
    from mathexam.llm.base import quota_day
    with connect() as conn:
        by_status = {r["status"]: r["n"] for r in conn.execute(
            "SELECT status, count(*) AS n FROM source_files GROUP BY status")}
        queue = conn.execute(
            "SELECT priority, count(*) AS files, sum(size_bytes) AS bytes,"
            "       sum(CASE WHEN file_ext IN ('.pdf') THEN 1 ELSE 0 END) AS pdfs"
            "  FROM source_files WHERE status IN ('staged', 'extracting') GROUP BY priority ORDER BY priority"
        ).fetchall()
        usage = conn.execute("SELECT model, requests, input_tokens, output_tokens FROM llm_usage"
                             " WHERE day = %s AND provider = 'gemini' ORDER BY model",
                             (quota_day("gemini"),)).fetchall()
    for q in queue:  # rough: ~2 requests per Word file, ~4 per PDF
        q["est_requests"] = 2 * (q["files"] - q["pdfs"]) + 4 * q["pdfs"]
    return {"files_by_status": by_status, "staged_by_priority": queue, "gemini_usage_today": usage,
            "note": "Free-tier quota is about 20 requests per model per day; it resets at midnight Pacific time."}


@mcp.tool()
def set_priority(path_pattern: str, priority: int, min_pages: int | None = None) -> dict:
    """Set the extraction priority (lower = sooner; default 100) of registered files whose location path
    matches `path_pattern` (case-insensitive regex on the path relative to the library, e.g. 'חוברת|אוסף').
    min_pages: only PDFs with at least this many pages (e.g. 40, to push large compilations back)."""
    from mathexam.ingest.priority import set_priority as _set
    return _set(path_pattern, priority, min_pages)


@mcp.tool()
def extract_file(file_id: int, route: str = "auto", force: bool = False) -> dict:
    """(Re-)extract exercises from one registered, staged file and store them as pending_review.

    route: auto (native for clean Word files, page-vision for PDFs/images/garbled Word) | native | vision.
    force: also replace exercises that were already approved.
    Uses the LLM budget: about 1 request per 14K characters (native) or per 3 pages (vision).
    """
    from mathexam.extract.run import extract_file as _extract
    return _extract(file_id, route=route, force=force)


@mcp.tool()
def render_doc_to_images(file_id: int) -> dict:
    """Render a registered file's pages to 200-DPI PNGs (Word files via LibreOffice). Returns container paths
    (`pages`, for the other tools) and Windows paths (`read_paths`, to view with Read)."""
    from mathexam.config import get_settings
    from mathexam.extract.images import render_pages
    with connect() as conn:
        f = conn.execute("SELECT sha256, staged_path FROM source_files WHERE id = %s", (file_id,)).fetchone()
    if not f or not f["staged_path"]:
        return {"error": f"file {file_id} not found or not staged"}
    from pathlib import Path
    from mathexam.review import host_path
    pages = render_pages(Path(f["staged_path"]), get_settings().data_dir / "pages" / f["sha256"][:16])
    return {"file_id": file_id, "pages": [str(p) for p in pages], "read_paths": [host_path(p) for p in pages]}


@mcp.tool()
def extract_hebrew_math_page(page_image_path: str, file_name: str = "", hints: dict | None = None) -> dict:
    """Run the vision extraction on one page image and return the exercises JSON (nothing is saved).
    Diagram bboxes are [ymin, xmin, ymax, xmax] normalized to 0-1000 within the page."""
    from pathlib import Path

    from mathexam.extract import images, prompts
    from mathexam.extract.schema import ExtractionResult
    from mathexam.llm import ImagePart, TextPart, get_provider
    prepared = images.llm_png(Path(page_image_path))
    if prepared is None:
        return {"error": "image not readable or too small"}
    parts = [TextPart(prompts.VISION_MODE),
             TextPart(prompts.context_block(file_name or Path(page_image_path).name, "", hints or {}, "page 1 of 1",
                                            None)),
             TextPart("[PAGE 1]"), ImagePart(prepared[0])]
    result, meta = get_provider().generate(parts, ExtractionResult, prompts.SYSTEM)
    return {"meta": meta, **result.model_dump()}


@mcp.tool()
def crop_diagram_image(page_image_path: str, bbox: list[int], output_path: str) -> dict:
    """Crop a figure from an image using [ymin, xmin, ymax, xmax] normalized 0-1000 (with slight padding).
    Open the result with Read to check that it's tight and complete."""
    from pathlib import Path

    from mathexam.extract import images
    if not images.valid_bbox(bbox):
        return {"error": f"invalid bbox {bbox}; expected 4 ints with 0 <= ymin < ymax <= 1000, 0 <= xmin < xmax <= 1000"}
    w, h = images.crop(Path(page_image_path), bbox, Path(output_path))
    return {"output_path": output_path, "width_px": w, "height_px": h}


@mcp.tool()
def validate_latex(text: str) -> dict:
    """Check every $...$ / $$...$$ segment of a Hebrew+LaTeX exercise text: conversion to MathML must succeed,
    braces must balance, and no $ may be left unpaired."""
    from mathexam.extract.latex import validate
    return validate(text)


# ------------------------------------------------------------------ phase 3
@mcp.tool()
def upsert_exercise_db(source_file_id: int, hebrew_latex_text: str, exercise_id: int | None = None,
                       source_question_no: str | None = None, source_page: int | None = None,
                       source_ref: str | None = None, ordinal: int | None = None, grade: int | None = None,
                       level: str | None = None, bagrut_code: str | None = None, domain: str | None = None,
                       topics: list[str] | None = None, difficulty: int | None = None,
                       sub_points: list[dict] | None = None, total_points: int | None = None,
                       solution_text: str | None = None, solution_short: str | None = None,
                       diagrams: list[dict] | None = None,
                       extraction_method: str = "vision_claude", confidence: float | None = None,
                       notes: str | None = None) -> dict:
    """Save one exercise you transcribed or corrected yourself, as pending_review.

    exercise_id: replace that exercise (it goes back to pending_review); omit it to insert a new one.
    Fields left out keep their stored value on replace. Tags are normalized to the israeli-math-curriculum
    codes (a questionnaire code sets the level and, for 35371/35372, the grade); unknown values are flagged.
    sub_points: [{"label": "א", "points": 8}, ...].
    solution_text: the long solution (explanation ending with the final values); solution_short: final values only.
    diagrams: [{"file_path": "/data/...png" (from crop_diagram_image), "source_page": 2,
                "bbox": [ymin, xmin, ymax, xmax] 0-1000, "kind": "diagram|graph|table|question_image|other"}].
                Given → replaces the exercise's diagrams; omitted → unchanged.
    extraction_method: vision_claude (default) | manual. notes: what you fixed, kept for the reviewer.
    Returns the stored tags, review notes, LaTeX check and near-duplicate result.
    """
    from mathexam.bank import UpsertError, upsert_exercise
    fields = {k: v for k, v in {
        "source_question_no": source_question_no, "source_page": source_page, "source_ref": source_ref,
        "ordinal": ordinal, "grade": grade, "level": level, "bagrut_code": bagrut_code, "domain": domain,
        "topics": topics, "difficulty": difficulty, "sub_points": sub_points, "total_points": total_points,
        "solution_text": solution_text, "solution_short": solution_short}.items() if v is not None}
    try:
        return upsert_exercise(source_file_id=source_file_id, hebrew_latex_text=hebrew_latex_text,
                               exercise_id=exercise_id, diagrams=diagrams, extraction_method=extraction_method,
                               confidence=confidence, notes=notes, **fields)
    except UpsertError as e:
        return {"error": str(e)}


# ------------------------------------------------------------------ phase 4
def _review_call(fn, *args, **kwargs) -> dict:
    from mathexam.review import ReviewError
    try:
        return fn(*args, **kwargs)
    except ReviewError as e:
        return {"error": str(e)}


@mcp.tool()
def list_review_queue(status: str = "pending_review", filter: str = "all", file_id: int | None = None,
                      job_id: int | None = None, limit: int = 20, offset: int = 0) -> dict:
    """List exercises for review with a 160-character preview, tags and review notes, ordered by file and position.

    status: pending_review (default) | approved | needs_reextract | duplicate | rejected
    filter: all | flagged (needs_review) | clean | near_duplicates | invalid_latex | with_diagrams |
            missing_or_invalid_tags
    file_id / job_id: limit to one source file or ingestion job. limit: up to 100; page with offset.
    Also returns totals by status, the number of flagged pending exercises and the matching count.
    """
    from mathexam.review import list_review_queue as _list
    return _review_call(_list, status, filter, file_id, job_id, limit, offset)


@mcp.tool()
def get_exercise(exercise_id: int, include_source: bool = False) -> dict:
    """The full exercise: text, solution, sub-points, tags, review notes, diagrams (Windows paths to open with
    Read), a LaTeX check, and the near-duplicate it matches (with its text).

    include_source: also the source to compare against. Word files extracted natively give the matching
    paragraphs ("docx_snippet", with paths of the images they reference); PDFs, images and garbled Word files
    give the page images of the pages it was extracted from ("page_images"). Open them with Read.
    """
    from mathexam.review import get_exercise as _get
    return _review_call(_get, exercise_id, include_source)


@mcp.tool()
def update_exercise(exercise_id: int, status: str | None = None, review_note: str | None = None,
                    duplicate_of: int | None = None, hebrew_latex_text: str | None = None,
                    solution_text: str | None = None, solution_short: str | None = None,
                    source_question_no: str | None = None,
                    source_ref: str | None = None, total_points: int | None = None,
                    sub_points: list[dict] | None = None, grade: int | None = None, level: str | None = None,
                    bagrut_code: str | None = None, domain: str | None = None, topics: list[str] | None = None,
                    difficulty: int | None = None, lock_tags: bool = True) -> dict:
    """Fix an exercise and/or record a review decision. Only the fields you pass change.

    status: approved (LaTeX must be valid and a domain set; clears the near-duplicate flag) |
            duplicate (needs duplicate_of, or uses the near_duplicate_of match) |
            needs_reextract / rejected (need a review_note saying what's wrong) | pending_review.
    Tags are validated against the israeli-math-curriculum codes (an invalid value is an error, not stored).
    Setting bagrut_code also sets the matching level. lock_tags (default true): tags you set are locked
    against automatic retagging; the curriculum-classifier passes lock_tags=false and can't change locked tags.
    A text, topics or domain change rebuilds the search vector and re-runs the near-duplicate check.
    """
    from mathexam.review import update_exercise as _update
    changes = {"hebrew_latex_text": hebrew_latex_text, "solution_text": solution_text,
               "solution_short": solution_short,
               "source_question_no": source_question_no, "source_ref": source_ref, "total_points": total_points,
               "sub_points": sub_points, "grade": grade, "level": level, "bagrut_code": bagrut_code,
               "domain": domain, "topics": topics, "difficulty": difficulty}
    return _review_call(_update, exercise_id, status=status, review_note=review_note, duplicate_of=duplicate_of,
                        lock_tags=lock_tags, **changes)


@mcp.tool()
def bulk_approve(job_id: int | None = None, file_id: int | None = None, sample_checked: bool = False) -> dict:
    """Approve all trusted exercises of an ingestion job or a source file at once: natively extracted Word
    exercises that are unflagged, have valid LaTeX and a domain, and aren't near-duplicates.

    First call without sample_checked: nothing changes; it returns the eligible count and a 1-in-10 sample.
    Review the sample (get_exercise with include_source=true), fix or flag problems, then call again with
    sample_checked=true. PDF/image sources and flagged exercises always need one-by-one review.
    """
    from mathexam.review import bulk_approve as _bulk
    return _review_call(_bulk, job_id, file_id, sample_checked)


# ------------------------------------------------------------------ phase 5
@mcp.tool()
def compile_rtl_word_exam(exercise_ids: list[int], header_info: dict | None = None, output_path: str | None = None,
                          options: dict | None = None) -> dict:
    """Compile exercises, in the given order, into an RTL Hebrew .docx exam with native Word equations.

    header_info: title, school, grade, date, duration, instructions (text with newlines, or a list), closing
      (default "בהצלחה!"), points_per_question {exercise_id: points}, sub_points {exercise_id: {"א": 8, ...}}.
      Stored sub-points are shown only when they add up to the question's points.
    output_path: a file name or path under /data/exports (default exam_YYYYMMDD_HHMM.docx). Existing files are
      never overwritten; a _2, _3... suffix is added.
    options: answer_key (also write <name>_answers.docx from the stored solutions; answer_key_form: both (default:
      final answer, then the full solution) | short | long), version_b (also write
      <name>_B.docx with the questions shuffled; seed optional), one_per_page, allow_unapproved (draft with
      exercises not yet approved), preview (render the first pages to PNG for checking; open with Read).
    Returns container and Windows paths of every file, the number of equations and how many failed to convert
    (those appear as plain LaTeX in the document), and warnings (points not adding up to 100, missing solutions).
    """
    from mathexam.exam_compiler import CompileError, compile_exam
    try:
        return compile_exam(exercise_ids, header_info, output_path, options)
    except CompileError as e:
        return {"error": str(e)}


# ------------------------------------------------------------------ phase 6
@mcp.tool()
def hybrid_exercise_search(query_text: str = "", grade: int | str | None = None, level: str | list[str] | None = None,
                           domain: str | list[str] | None = None, bagrut_code: str | list[str] | None = None,
                           difficulty: int | list[int] | None = None, has_diagram: bool | None = None,
                           topics: list[str] | None = None, status: str = "approved",
                           source_type: str | list[str] | None = None, exclude_ids: list[int] | None = None,
                           limit: int = 15, offset: int = 0, keywords: str | list[str] | None = None,
                           exam_year: int | list[int] | None = None,
                           exam_season: str | list[str] | None = None) -> dict:
    """Search the exercise bank: hard filters, then a ranking of the query text by meaning (bge-m3 vectors),
    text similarity, word match and topic tags, fused with RRF.

    query_text: short Hebrew topic words, e.g. "סדרה חשבונית סכום" (optional; without it, filtered rows in
      source order). Filters (codes from israeli-math-curriculum; lists mean "any of"): grade 7-12 (or ז-יב),
      level U3/U4/U5/MS_A..., domain (code or Hebrew name, e.g. ["LP","SPACE"]), bagrut_code, difficulty 1-3,
      has_diagram, source_type (EXAM/MOCK/BAGRUT/WORKSHEET/COLLECTION/TEACHING), exclude_ids.
    topics: topic tags to rank higher (soft, not a filter).
    keywords: library folder names or date keywords the exercise must carry (any of; partial match), e.g.
      "שאלון 173", "בגרויות 172", "קיץ 2023". exam_year: civil year of the exam session (e.g. 2023; תשפ"ג = 2023).
      exam_season: קיץ / חורף (or summer / winter).
    status: approved (default; only these compile into a real exam) | pending_review | needs_reextract | any.
    Returns the filters as understood, total_filtered (rows passing the filters), matched, and results with
    id, tags, difficulty, diagram count, sub-question count, source, a text snippet and which rankings matched.
    A near-duplicate whose canonical exercise also matched is hidden and listed under near_duplicates_hidden.
    """
    from mathexam.search import SearchError
    from mathexam.search import hybrid_exercise_search as _search
    try:
        return _search(query_text, grade, level, domain, bagrut_code, difficulty, has_diagram, topics, status,
                       source_type, exclude_ids, limit, offset, keywords=keywords, exam_year=exam_year,
                       exam_season=exam_season)
    except SearchError as e:
        return {"error": str(e)}


if __name__ == "__main__":
    mcp.run()
