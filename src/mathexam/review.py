"""Phase 4: the review loop (MCP list_review_queue, get_exercise, update_exercise, bulk_approve).

Only approved exercises are searchable by default. A reviewer (the extraction-reviewer agent or the
teacher) looks at each pending exercise next to its source and approves, fixes, marks it a duplicate,
or sends it back for re-extraction.
"""

from __future__ import annotations

import logging
import re
from difflib import SequenceMatcher
from pathlib import Path, PurePosixPath, PureWindowsPath

from psycopg.types.json import Jsonb

from mathexam.config import get_settings
from mathexam.db import connect
from mathexam.extract import latex, normalize

log = logging.getLogger(__name__)

STATUSES = {"pending_review", "approved", "needs_reextract", "duplicate", "rejected"}
TAG_FIELDS = ("grade", "level", "bagrut_code", "domain", "topics", "difficulty")
TEXT_FIELDS = ("hebrew_latex_text", "solution_text", "solution_short", "source_question_no", "source_ref", "total_points",
               "sub_points")
FILTERS = {
    "all": "true",
    "flagged": "e.needs_review",
    "clean": "NOT e.needs_review",
    "near_duplicates": "e.near_duplicate_of IS NOT NULL",
    "invalid_latex": "coalesce((e.extraction_meta->'latex'->>'ok')::boolean, true) = false",
    "with_diagrams": "e.diagram_count > 0",
    "missing_or_invalid_tags": (
        "(e.domain IS NULL OR e.level IS NULL OR e.grade IS NULL OR e.difficulty IS NULL OR e.topics = '{}'"
        " OR (e.bagrut_code IS NOT NULL AND e.bagrut_code NOT IN (SELECT code FROM ref_bagrut)))"),
}


class ReviewError(ValueError):
    pass


def host_path(p: str | Path | None) -> str | None:
    """Container path -> Windows path the Read tool can open (/data and /app are bind mounts of the project)."""
    if p is None:
        return None
    s, root = str(p), get_settings().host_project_dir
    if not root:
        return s
    for prefix, sub in (("/data/", "data/"), ("/app/", "")):
        if s.startswith(prefix):
            return str(PureWindowsPath(root, *PurePosixPath(sub + s[len(prefix):]).parts))
    return s


# ------------------------------------------------------------------ list
def list_review_queue(status: str = "pending_review", filter: str = "all", file_id: int | None = None,
                      job_id: int | None = None, limit: int = 20, offset: int = 0) -> dict:
    if status not in STATUSES:
        raise ReviewError(f"status must be one of {sorted(STATUSES)}")
    if filter not in FILTERS:
        raise ReviewError(f"filter must be one of {sorted(FILTERS)}")
    where, params = ["e.status = %s", FILTERS[filter]], [status]
    if file_id is not None:
        where.append("e.source_file_id = %s")
        params.append(file_id)
    if job_id is not None:
        where.append("f.job_id = %s")
        params.append(job_id)
    cond = " AND ".join(where)
    with connect() as conn:
        total = conn.execute(f"SELECT count(*) AS n FROM exercises e JOIN source_files f ON f.id = e.source_file_id"
                             f" WHERE {cond}", params).fetchone()["n"]
        rows = conn.execute(
            "SELECT e.id, e.source_file_id AS file_id, f.file_name, e.ordinal, e.source_question_no AS q,"
            "       e.source_ref, e.grade, e.level, e.bagrut_code, e.domain, e.topics, e.difficulty,"
            "       e.diagram_count, e.needs_review, e.metadata_notes, e.near_duplicate_of, e.extraction_method,"
            "       round(e.extraction_confidence::numeric, 2) AS confidence, left(e.hebrew_latex_text, 160) AS preview"
            "  FROM exercises e JOIN source_files f ON f.id = e.source_file_id"
            f" WHERE {cond} ORDER BY e.source_file_id, e.ordinal, e.id LIMIT %s OFFSET %s",
            (*params, max(1, min(limit, 100)), max(0, offset))).fetchall()
        by_status = {r["status"]: r["n"] for r in conn.execute(
            "SELECT status, count(*) AS n FROM exercises GROUP BY status")}
        flagged = conn.execute("SELECT count(*) AS n FROM exercises WHERE status = 'pending_review'"
                               " AND needs_review").fetchone()["n"]
    return {"totals_by_status": by_status, "pending_flagged": flagged, "matching": total, "offset": offset,
            "items": rows}


# ------------------------------------------------------------------ get
def _plain_key(text: str) -> str:
    return re.sub(r"[\W_]+", "", latex.plain_text(text))


def docx_snippet(staged: Path, work_dir: Path, exercise_text: str) -> dict:
    """The paragraphs of the Word file that best match the exercise, plus the images they reference."""
    from mathexam.extract import docx_native
    doc = docx_native.load(staged, work_dir)
    paras = doc.markdown.split("\n\n")
    keys = [_plain_key(p) for p in paras]
    target = _plain_key(exercise_text)
    head = target[:30]
    start = next((i for i, k in enumerate(keys) if head and head in k), None)
    if start is None:  # fall back to the paragraph most similar to the exercise's opening
        scores = [SequenceMatcher(None, head, k[:60], autojunk=False).ratio() for k in keys]
        start = max(range(len(paras)), key=scores.__getitem__) if paras else 0
    end, size = start, 0
    while end < len(paras) and size < len(target) * 1.2 + 50:
        size += len(keys[end])
        end += 1
    lo, hi = max(0, start - 1), min(len(paras), end + 1)  # one paragraph of context on each side
    snippet = "\n\n".join(paras[lo:hi])
    ids = [int(x) for x in re.findall(r"\[IMG (\d+)\]", snippet)]
    return {"kind": "docx_snippet", "text": snippet,
            "images": {i: host_path(doc.images[i].path) for i in ids if i in doc.images}}


def _pages_for(ex: dict) -> list[int]:
    pages: set[int] = set()
    for part in (ex["extraction_meta"] or {}).get("parts") or []:
        if m := re.match(r"pages? (\d+)(?:-(\d+))?", str(part)):
            a = int(m.group(1))
            pages.update(range(a, int(m.group(2) or a) + 1))
    if ex["source_page"]:
        pages.add(ex["source_page"])
    return sorted(pages)


def get_exercise(exercise_id: int, include_source: bool = False) -> dict:
    with connect() as conn:
        ex = conn.execute(
            "SELECT e.*, (e.embedding IS NOT NULL) AS has_vector, f.file_name, f.file_ext, f.sha256, f.staged_path,"
            "       (SELECT array_agg(l.source_uri ORDER BY l.id) FROM source_file_locations l"
            "         WHERE l.source_file_id = f.id) AS locations"
            "  FROM exercises e JOIN source_files f ON f.id = e.source_file_id WHERE e.id = %s",
            (exercise_id,)).fetchone()
        if ex is None:
            raise ReviewError(f"exercise {exercise_id} not found")
        diagrams = conn.execute("SELECT ordinal, kind, origin, source_page, bbox, width_px, height_px, file_path"
                                " FROM diagrams WHERE exercise_id = %s ORDER BY ordinal", (exercise_id,)).fetchall()
        dup = None
        if ex["near_duplicate_of"]:
            dup = conn.execute("SELECT e.id, e.status, e.source_file_id, f.file_name, e.source_ref,"
                               "       e.hebrew_latex_text FROM exercises e JOIN source_files f"
                               " ON f.id = e.source_file_id WHERE e.id = %s", (ex["near_duplicate_of"],)).fetchone()
    for d in diagrams:
        d["path"] = host_path(d.pop("file_path"))
    out = {k: v for k, v in ex.items() if k not in ("embedding", "tsv", "sha256", "staged_path")}
    out.update({"diagrams": diagrams, "near_duplicate": dup, "latex_check": latex.validate(ex["hebrew_latex_text"])})
    if include_source:
        out["source"] = _source(ex)
    return out


def _source(ex: dict) -> dict:
    s = get_settings()
    if not ex["staged_path"]:
        return {"error": "the source file isn't staged"}
    staged = Path(ex["staged_path"])
    route = (ex["extraction_meta"] or {}).get("route")
    try:
        if route == "native" and staged.suffix.lower() == ".docx":
            return docx_snippet(staged, s.data_dir / "work" / ex["sha256"][:16], ex["hebrew_latex_text"])
        from mathexam.extract.images import render_pages
        pages = render_pages(staged, s.data_dir / "pages" / ex["sha256"][:16])
        wanted = _pages_for(ex) or list(range(1, len(pages) + 1))[:4]
        return {"kind": "page_images", "pages": {n: host_path(pages[n - 1]) for n in wanted if 0 < n <= len(pages)},
                "page_count": len(pages)}
    except Exception as e:  # noqa: BLE001 - the review can still go on without the source
        log.warning("source for exercise %s failed: %s", ex["id"], e)
        return {"error": f"{type(e).__name__}: {e}"[:300]}


# ------------------------------------------------------------------ update
def _check_tag(field: str, value):
    if field == "topics":
        if not isinstance(value, list):
            raise ReviewError("topics must be a list of strings")
        return [t.strip() for t in value if isinstance(t, str) and t.strip()][:8]
    fn = {"grade": normalize.grade, "level": normalize.level, "bagrut_code": normalize.bagrut,
          "domain": normalize.domain, "difficulty": normalize.difficulty}[field]
    norm = fn(value)
    if norm is None:
        raise ReviewError(f"invalid {field}: {value!r} (see the israeli-math-curriculum codes)")
    return norm


def update_exercise(exercise_id: int, *, status: str | None = None, review_note: str | None = None,
                    duplicate_of: int | None = None, lock_tags: bool = True, **changes) -> dict:
    """Edit an exercise and/or set its review status. See the MCP tool docstring for the rules."""
    unknown = set(changes) - set(TAG_FIELDS) - set(TEXT_FIELDS)
    if unknown:
        raise ReviewError(f"unknown field(s): {', '.join(sorted(unknown))}")
    changes = {k: v for k, v in changes.items() if v is not None}
    if status is not None and status not in STATUSES:
        raise ReviewError(f"status must be one of {sorted(STATUSES)}")
    with connect() as conn:
        ex = conn.execute("SELECT * FROM exercises WHERE id = %s FOR UPDATE", (exercise_id,)).fetchone()
        if ex is None:
            raise ReviewError(f"exercise {exercise_id} not found")
        sets: dict = {}

        tags = {k: _check_tag(k, changes[k]) for k in TAG_FIELDS if k in changes}
        if tags:
            if ex["tags_locked"] and not lock_tags:
                raise ReviewError(f"exercise {exercise_id} has reviewer-locked tags; leave them as they are")
            if "bagrut_code" in tags and "level" not in tags:  # keep level consistent with the questionnaire
                ref = normalize.load_ref_bagrut(conn).get(tags["bagrut_code"])
                if ref:
                    tags["level"] = ref["level"]
            sets.update(tags)
            if lock_tags:
                sets["tags_locked"] = True

        for k in TEXT_FIELDS:
            if k in changes:
                v = changes[k]
                sets[k] = Jsonb(v) if k == "sub_points" else v
        text = changes.get("hebrew_latex_text", ex["hebrew_latex_text"])
        check = latex.validate(text)
        if "hebrew_latex_text" in changes:
            if not text.strip():
                raise ReviewError("hebrew_latex_text is empty")
            sets["plain_text"] = latex.plain_text(text)
            meta = dict(ex["extraction_meta"] or {})
            meta["latex"] = check
            meta["edited"] = True
            sets["extraction_meta"] = Jsonb(meta)

        if review_note is not None:
            sets["review_note"] = review_note
        if status is not None:
            domain = sets.get("domain", ex["domain"])
            if status == "approved":
                if not check["ok"]:
                    raise ReviewError(f"can't approve: invalid LaTeX {check['invalid'][:2]}"
                                      + (" and an unpaired $" if check["unpaired_dollar"] else ""))
                if domain is None:
                    raise ReviewError("can't approve without a domain")
                sets.update(needs_review=False, near_duplicate_of=None, near_duplicate_score=None)
            elif status == "duplicate":
                target = duplicate_of or ex["near_duplicate_of"]
                if target is None or target == exercise_id:
                    raise ReviewError("status 'duplicate' needs duplicate_of (or a near_duplicate_of match)")
                if conn.execute("SELECT 1 FROM exercises WHERE id = %s", (target,)).fetchone() is None:
                    raise ReviewError(f"exercise {target} not found")
                sets["near_duplicate_of"] = target
            elif status in ("needs_reextract", "rejected") and not (review_note or ex["review_note"]):
                raise ReviewError(f"status '{status}' needs a review_note saying what's wrong")
            sets["status"] = status
        if not sets:
            raise ReviewError("nothing to change")

        cols = ", ".join(f"{k} = %({k})s" for k in sets) + (", reviewed_at = now()" if status else "")
        conn.execute(f"UPDATE exercises SET {cols} WHERE id = %(id)s", {**sets, "id": exercise_id})
        conn.commit()

    indexing = None
    if "hebrew_latex_text" in changes or {"topics", "domain"} & set(changes):
        from mathexam.index import index_exercises
        try:  # the trigger cleared the vector; rebuild it and re-check duplicates (pending exercises only)
            indexing = index_exercises(ids=[exercise_id], do_retag=False)
        except Exception as e:  # noqa: BLE001 - the hourly pass will catch up
            indexing = {"error": f"{type(e).__name__}: {e}"[:200]}
    with connect() as conn:
        row = conn.execute("SELECT id, status, needs_review, tags_locked, grade, level, bagrut_code, domain, topics,"
                           " difficulty, near_duplicate_of, review_note, (embedding IS NOT NULL) AS has_vector"
                           " FROM exercises WHERE id = %s", (exercise_id,)).fetchone()
    return {**row, "changed": sorted(sets), "latex_ok": check["ok"], "indexing": indexing}


# ------------------------------------------------------------------ bulk approve
BULK_ELIGIBLE = (
    "e.status = 'pending_review' AND NOT e.needs_review AND e.near_duplicate_of IS NULL AND e.domain IS NOT NULL"
    " AND e.extraction_method = 'docx_native'"
    " AND coalesce((e.extraction_meta->'latex'->>'ok')::boolean, false)")


def bulk_approve(job_id: int | None = None, file_id: int | None = None, sample_checked: bool = False) -> dict:
    """Approve the trusted, unflagged exercises of a job or file (Word sources only). Without sample_checked,
    nothing changes: it returns the candidates and a 1-in-10 sample to check first."""
    if job_id is None and file_id is None:
        raise ReviewError("give a job_id or a file_id")
    where, params = [BULK_ELIGIBLE], []
    if job_id is not None:
        where.append("f.job_id = %s")
        params.append(job_id)
    if file_id is not None:
        where.append("e.source_file_id = %s")
        params.append(file_id)
    cond = " AND ".join(where)
    with connect() as conn:
        ids = [r["id"] for r in conn.execute(
            f"SELECT e.id FROM exercises e JOIN source_files f ON f.id = e.source_file_id WHERE {cond}"
            " ORDER BY e.id", params)]
        scope = "e.source_file_id = %s" if file_id is not None else "f.job_id = %s"
        left_out = conn.execute(
            "SELECT count(*) AS n FROM exercises e JOIN source_files f ON f.id = e.source_file_id"
            f" WHERE e.status = 'pending_review' AND {scope} AND NOT ({BULK_ELIGIBLE})",
            (file_id if file_id is not None else job_id,)).fetchone()["n"]
        if not sample_checked:
            sample = ids[::10] if len(ids) >= 10 else ids[:1]
            return {"approved": 0, "eligible": len(ids), "not_eligible_pending": left_out, "sample_to_check": sample,
                    "next": "check the sample with get_exercise(include_source=true), fix or flag what's wrong, "
                            "then call again with sample_checked=true"}
        n = conn.execute("UPDATE exercises SET status = 'approved', reviewed_at = now(),"
                         " review_note = coalesce(review_note, 'bulk-approved after a 1-in-10 sample check')"
                         " WHERE id = ANY(%s) AND status = 'pending_review' AND NOT needs_review", (ids,)).rowcount
        conn.commit()
    return {"approved": n, "not_eligible_pending": left_out,
            "note": "PDF/image sources and flagged exercises need one-by-one review"}
