"""Extraction orchestrator: staged file → LLM (native or page-vision route) → exercises + diagrams in the DB.

Route 'auto': .docx uses the native route unless its text is garbled (PDF-converted documents), then the
page-vision route. PDFs and images always use page-vision.
"""

from __future__ import annotations

import logging
import re
import shutil
from dataclasses import dataclass, field
from pathlib import Path

from psycopg.types.json import Jsonb

from mathexam.config import get_settings
from mathexam.db import connect
from mathexam.extract import docx_native, images as img, latex, normalize, prompts
from mathexam.extract.fixups import fix_result
from mathexam.extract.schema import ExtractionResult, Exercise
from mathexam.ingest.exam_date import date_keywords, merge_keywords, parse_exam_date
from mathexam.ingest.hints import _school_year
from mathexam.llm import (BudgetExceeded, ImagePart, OutputTruncated, Provider, ProviderUnavailable, TextPart,
                          get_provider)

log = logging.getLogger(__name__)
PAGES_PER_REQUEST = 3
TAIL_CHARS = 700
LOW_CONFIDENCE = 0.6
TEXT_LAYER_MAX_CHARS = 20000   # garbled Word files: send their text layer along with the pages if it fits


@dataclass
class Item:
    """An extracted exercise plus where its images come from."""
    ex: Exercise
    image_files: dict[int, Path] = field(default_factory=dict)   # native: image_id -> file
    page_files: dict[int, Path] = field(default_factory=dict)    # vision: page -> file
    parts: list[str] = field(default_factory=list)                # chunk/page ranges it came from


class ExtractionError(RuntimeError):
    pass


# ---------------------------------------------------------------- LLM calls per route
def _split_chunk(ch: docx_native.Chunk) -> list[docx_native.Chunk]:
    blocks = ch.text.split("\n\n")
    if len(blocks) < 2:
        return []
    mid = len(blocks) // 2
    halves = ["\n\n".join(blocks[:mid]), "\n\n".join(blocks[mid:])]
    return [docx_native.Chunk(ch.index, h, [int(x) for x in re.findall(r"\[IMG (\d+)\]", h)]) for h in halves]


def _native(provider: Provider, f: dict, doc: docx_native.NativeDoc) -> tuple[list[Item], list, list[dict]]:
    items, answers, calls = [], [], []
    chunk_list = docx_native.chunks(doc)
    files = {i: d.path for i, d in doc.images.items()}
    tail: str | None = None

    def run_chunk(ch: docx_native.Chunk, label: str, depth: int = 0) -> None:
        nonlocal tail
        parts = [TextPart(prompts.NATIVE_MODE),
                 TextPart(prompts.context_block(f["file_name"], f["rel_path"], f["hints"], label, tail)),
                 TextPart("DOCUMENT TEXT:\n" + ch.text)]
        for i in ch.image_ids:
            if i in doc.images:
                parts += [TextPart(f"[IMG {i}]"), ImagePart(doc.images[i].data)]
        try:
            result, meta = provider.generate(parts, ExtractionResult, prompts.SYSTEM)
        except OutputTruncated:
            halves = _split_chunk(ch) if depth < 2 else []
            if not halves:
                raise
            log.info("%s: output truncated, splitting %s in two", f["file_name"], label)
            for k, h in enumerate(halves, start=1):
                run_chunk(h, f"{label}, half {k}/2", depth + 1)
            return
        result = fix_result(result)
        calls.append({**meta, "chunk": label, "images": len(ch.image_ids), "exercises": len(result.exercises),
                      "exam_date": result.exam_date})
        items.extend(Item(ex, image_files=files, parts=[label]) for ex in result.exercises)
        answers.extend(result.answers)
        tail = ch.text[-TAIL_CHARS:]

    for ch in chunk_list:
        run_chunk(ch, f"chunk {ch.index} of {len(chunk_list)}")
    return items, answers, calls


def _vision(provider: Provider, f: dict, pages: list[Path],
            text_layer: str | None = None) -> tuple[list[Item], list, list[dict]]:
    items, answers, calls = [], [], []
    page_files = {n: p for n, p in enumerate(pages, start=1)}
    tail = None
    batches = [list(range(i, min(i + PAGES_PER_REQUEST, len(pages)) + 1))
               for i in range(1, len(pages) + 1, PAGES_PER_REQUEST)]

    def run_batch(nums: list[int]) -> None:
        nonlocal tail
        label = f"pages {nums[0]}-{nums[-1]} of {len(pages)}"
        parts = [TextPart(prompts.VISION_MODE),
                 TextPart(prompts.context_block(f["file_name"], f["rel_path"], f["hints"], label, tail))]
        if text_layer:
            parts.append(TextPart(f"{prompts.TEXT_LAYER}\n{text_layer}"))
        for n in nums:
            prepared = img.llm_png(page_files[n])
            if prepared:
                parts += [TextPart(f"[PAGE {n}]"), ImagePart(prepared[0])]
        try:
            result, meta = provider.generate(parts, ExtractionResult, prompts.SYSTEM)
        except OutputTruncated:
            if len(nums) == 1:
                raise
            log.info("%s: output truncated, retrying %s one page at a time", f["file_name"], label)
            for n in nums:
                run_batch([n])
            return
        result = fix_result(result)
        calls.append({**meta, "pages": nums, "exercises": len(result.exercises), "exam_date": result.exam_date})
        items.extend(Item(ex, page_files=page_files, parts=[label]) for ex in result.exercises)
        answers.extend(result.answers)
        if result.exercises:
            tail = result.exercises[-1].text[-TAIL_CHARS:]

    for nums in batches:
        run_batch(nums)
    return items, answers, calls


# ---------------------------------------------------------------- post-processing
def _same_question_across_parts(prev: Item, it: Item) -> bool:
    """A question split across two requests: same question number, different chunk/page batch."""
    a, b = prev.ex.source_question_no, it.ex.source_question_no
    return bool(a and b and a.strip() == b.strip() and prev.parts[-1] != it.parts[0])


def _merge_continuations(items: list[Item]) -> list[Item]:
    out: list[Item] = []
    for it in items:
        if out and (it.ex.continues_previous or _same_question_across_parts(out[-1], it)):
            prev = out[-1]
            e, p = it.ex, prev.ex
            p.text = f"{p.text.rstrip()}\n{e.text.lstrip()}"
            p.sub_parts += e.sub_parts
            p.diagrams += e.diagrams
            for k in ("solution_short", "solution_long"):
                if getattr(e, k):
                    setattr(p, k, f"{getattr(p, k) or ''}\n{getattr(e, k)}".strip())
            p.confidence = min(p.confidence, e.confidence)
            p.notes = "; ".join(x for x in (p.notes, e.notes) if x) or None
            prev.parts += it.parts
        else:
            out.append(it)
    return out


SINGLE_EXAM_TYPES = {"BAGRUT", "MOCK", "EXAM"}


def _harmonize_source_refs(items: list[Item], hints: dict) -> int:
    """One exam document has one source line. If the per-exercise source lines disagree on the year
    (OCR confusions such as ו/ג), use the line that matches the file's year hint, else the most common one."""
    if hints.get("source_type") not in SINGLE_EXAM_TYPES:
        return 0
    refs = [it.ex.source_ref for it in items if it.ex.source_ref]
    if len(set(refs)) < 2:
        return 0
    year = hints.get("school_year")
    matching = [r for r in refs if year and _school_year(r) == year]
    best = max(set(matching or refs), key=(matching or refs).count)
    changed = 0
    for it in items:
        if it.ex.source_ref and it.ex.source_ref != best:
            note = f"source_ref corrected from '{it.ex.source_ref}' (inconsistent with the document)"
            it.ex.notes = f"{it.ex.notes}; {note}" if it.ex.notes else note
            it.ex.source_ref = best
            changed += 1
    return changed


def _attach_answers(items: list[Item], answers: list) -> int:
    by_no: dict[str, list[Item]] = {}
    for it in items:
        if it.ex.source_question_no:
            by_no.setdefault(it.ex.source_question_no.strip(), []).append(it)
    attached = 0
    for a in answers:
        targets = by_no.get(str(a.question_no).strip(), [])
        # only fill gaps: an answer printed next to the question is more reliable than a separate answers section
        if len(targets) != 1:
            continue
        ex, used = targets[0].ex, False
        if a.short and not ex.solution_short:
            ex.solution_short, used = a.short, True
        if a.long and not ex.solution_long:
            ex.solution_long, used = a.long, True
        attached += used
    return attached


def _shared_images(items: list[Item]) -> dict[int, list[str]]:
    """Native route: an image referenced by more than one exercise -> review notes per item index."""
    users: dict[int, list[int]] = {}
    for k, it in enumerate(items):
        for i in {d.image_id for d in it.ex.diagrams if d.image_id is not None}:
            users.setdefault(i, []).append(k)
    notes: dict[int, list[str]] = {}
    for i, ks in users.items():
        if len(ks) > 1:
            qs = ", ".join(items[k].ex.source_question_no or f"#{k + 1}" for k in ks)
            for k in ks:
                notes.setdefault(k, []).append(f"image [IMG {i}] is assigned to several questions ({qs}): "
                                               "check which one it belongs to")
    return notes


DATE_LABELS = ("מועד הבחינה", "תאריך הבחינה")


def document_date(doc: docx_native.NativeDoc | None, calls: list[dict], hints: dict) -> dict | None:
    """The document's exam session: an explicit 'מועד הבחינה: ...' line in the Word text, else the line the
    LLM copied from the document, else the date in the file/folder name."""
    if doc is not None:
        for line in docx_native.strip_markers(doc.markdown).splitlines():
            if any(lbl in line for lbl in DATE_LABELS) and (d := parse_exam_date(line)):
                return d
    for c in calls:
        if d := parse_exam_date(c.get("exam_date")):
            return d
    return hints.get("exam_date")


def _materialize_diagrams(it: Item, out_dir: Path, ordinal: int) -> tuple[list[dict], list[str]]:
    rows, problems = [], []
    for k, d in enumerate(it.ex.diagrams, start=1):
        src = it.image_files.get(d.image_id) if d.image_id is not None else it.page_files.get(d.page)
        if src is None:
            problems.append(f"diagram {k}: unknown {'image' if d.image_id is not None else 'page'} reference")
            continue
        bbox = d.bbox if img.valid_bbox(d.bbox) else None
        if d.bbox and bbox is None:
            problems.append(f"diagram {k}: invalid bbox {d.bbox}")
        if bbox is None and d.page is not None:
            problems.append(f"diagram {k}: page figure without a valid bbox, skipped")
            continue
        out = out_dir / f"q{ordinal:03d}_{k}.png"
        try:
            w, h = img.crop(src, bbox, out)
        except (OSError, ValueError) as e:
            problems.append(f"diagram {k}: {e}")
            continue
        rows.append({"ordinal": k, "file_path": str(out), "origin": "crop" if bbox else "docx_media",
                     "source_page": d.page, "bbox": bbox, "width_px": w, "height_px": h,
                     "kind": d.kind if d.kind in {"diagram", "graph", "table", "question_image", "other"} else "other"})
    return rows, problems


# ---------------------------------------------------------------- storage
def _store(conn, f: dict, items: list[Item], exam_meta: dict, diagram_dir: Path, force: bool) -> dict:
    approved = conn.execute("SELECT count(*) AS n FROM exercises WHERE source_file_id = %s AND status = 'approved'",
                            (f["id"],)).fetchone()["n"]
    if approved and not force:
        raise ExtractionError(f"{approved} approved exercise(s) exist for this file; use force=True to replace")
    conn.execute("DELETE FROM exercises WHERE source_file_id = %s", (f["id"],))
    shutil.rmtree(diagram_dir, ignore_errors=True)

    hints = f["hints"] or {}
    doc_date = exam_meta.get("exam_date")
    folder_kw = hints.get("keywords") or []
    ref_bagrut = normalize.load_ref_bagrut(conn)
    exam_code = normalize.bagrut(hints.get("bagrut_code"))
    exam_id = conn.execute(
        "INSERT INTO exams (source_file_id, title, source_type, school_year, bagrut_code, grade, level, extraction_meta,"
        "   exam_season, exam_moed, exam_year, keywords)"
        " VALUES (%s, %s, %s, %s, %s, %s, %s, %s, %s, %s, %s, %s)"
        " ON CONFLICT (source_file_id) DO UPDATE SET title = EXCLUDED.title, source_type = EXCLUDED.source_type,"
        "   school_year = EXCLUDED.school_year, bagrut_code = EXCLUDED.bagrut_code, grade = EXCLUDED.grade,"
        "   level = EXCLUDED.level, extraction_meta = EXCLUDED.extraction_meta, exam_season = EXCLUDED.exam_season,"
        "   exam_moed = EXCLUDED.exam_moed, exam_year = EXCLUDED.exam_year, keywords = EXCLUDED.keywords RETURNING id",
        (f["id"], exam_meta.get("title"), hints.get("source_type") if hints.get("source_type") in normalize.SOURCE_TYPES else None,
         hints.get("school_year"), exam_code, normalize.grade(hints.get("grade")),
         ref_bagrut[exam_code]["level"] if exam_code in ref_bagrut else normalize.level(hints.get("level")),
         Jsonb(exam_meta), (doc_date or {}).get("season"), (doc_date or {}).get("moed"),
         (doc_date or {}).get("year"), merge_keywords(folder_kw, date_keywords(doc_date))),
    ).fetchone()["id"]
    shared = _shared_images(items) if exam_meta["route"] == "native" else {}

    stats = {"exercises": 0, "with_diagrams": 0, "needs_review": 0, "invalid_latex": 0}
    for ordinal, it in enumerate(items, start=1):
        e = it.ex
        fields, reasons = normalize.resolve(e.model_dump(), hints, ref_bagrut)
        check = latex.validate(e.text)
        if not check["ok"]:
            reasons.append(f"{len(check['invalid'])} invalid LaTeX segment(s)"
                           + (", unpaired $" if check["unpaired_dollar"] else ""))
            stats["invalid_latex"] += 1
        if e.confidence < LOW_CONFIDENCE:
            reasons.append(f"low confidence {e.confidence:.2f}")
        if exam_meta.get("degraded_source"):
            reasons.append("degraded source (scrambled PDF-to-Word conversion): check the wording against the original")
        diagram_rows, problems = _materialize_diagrams(it, diagram_dir, ordinal)
        reasons += problems + shared.get(ordinal - 1, [])
        ex_date = parse_exam_date(e.source_ref) or doc_date   # the exercise's own source line wins
        meta = {"route": exam_meta["route"], "parts": it.parts, "latex": check, "llm_notes": e.notes,
                "confidence": e.confidence}
        ex_id = conn.execute(
            "INSERT INTO exercises (exam_id, source_file_id, ordinal, source_question_no, source_page,"
            "  hebrew_latex_text, plain_text, sub_points, grade, level, bagrut_code, domain, topics, difficulty,"
            "  diagram_count, status, needs_review, metadata_notes, extraction_method, extraction_confidence,"
            "  source_ref, solution_text, total_points, extraction_meta, exam_season, exam_year, keywords,"
            "  solution_short)"
            " VALUES (%s,%s,%s,%s,%s,%s,%s,%s,%s,%s,%s,%s,%s,%s,%s,'pending_review',%s,%s,%s,%s,%s,%s,%s,%s,"
            "  %s,%s,%s,%s)"
            " RETURNING id",
            (exam_id, f["id"], ordinal, e.source_question_no,
             next((d["source_page"] for d in diagram_rows if d["source_page"]), None),
             e.text, latex.plain_text(e.text), Jsonb([s.model_dump() for s in e.sub_parts]),
             fields["grade"], fields["level"], fields["bagrut_code"], fields["domain"], fields["topics"],
             fields["difficulty"], len(diagram_rows), bool(reasons), "; ".join(reasons) or None,
             "docx_native" if exam_meta["route"] == "native" else f"vision_{exam_meta['provider']}",
             e.confidence, e.source_ref, e.solution_long, e.total_points, Jsonb(meta),
             (ex_date or {}).get("season"), (ex_date or {}).get("year"),
             merge_keywords(folder_kw, date_keywords(ex_date)), e.solution_short),
        ).fetchone()["id"]
        for d in diagram_rows:
            conn.execute(
                "INSERT INTO diagrams (exercise_id, ordinal, file_path, origin, source_page, bbox, width_px,"
                " height_px, kind) VALUES (%s,%s,%s,%s,%s,%s,%s,%s,%s)",
                (ex_id, d["ordinal"], d["file_path"], d["origin"], d["source_page"], d["bbox"], d["width_px"],
                 d["height_px"], d["kind"]))
        stats["exercises"] += 1
        stats["with_diagrams"] += bool(diagram_rows)
        stats["needs_review"] += bool(reasons)
    conn.execute("UPDATE source_files SET status = 'extracted', error = NULL WHERE id = %s", (f["id"],))
    return stats


# ---------------------------------------------------------------- public API
def _load_file(conn, file_id: int) -> dict:
    f = conn.execute(
        "SELECT f.id, f.sha256, f.file_name, f.file_ext, f.staged_path, f.hints, f.status, f.solution_for,"
        "       (SELECT rel_path FROM source_file_locations l WHERE l.source_file_id = f.id ORDER BY l.id LIMIT 1)"
        "       AS rel_path FROM source_files f WHERE f.id = %s", (file_id,)).fetchone()
    if f is None:
        raise ExtractionError(f"source file {file_id} not found")
    if not f["staged_path"]:
        raise ExtractionError(f"source file {file_id} isn't staged")
    return f


def choose_route(f: dict, doc: docx_native.NativeDoc | None, route: str) -> str:
    if route in ("native", "vision"):
        return route
    if f["file_ext"] != ".docx" and not str(f["staged_path"]).endswith(".docx"):
        return "vision"
    return "vision" if doc and doc.garble_score > docx_native.GARBLE_THRESHOLD else "native"


def extract_file(file_id: int, *, route: str = "auto", force: bool = False,
                 provider: Provider | None = None) -> dict:
    """Extract one staged file and store its exercises. Returns a summary dict."""
    s = get_settings()
    with connect() as conn:
        f = _load_file(conn, file_id)
    if f["solution_for"]:  # a solution file: attach its solutions to the exam instead of adding exercises
        from mathexam.extract.solutions import extract_solutions
        return extract_solutions(file_id, provider=provider, force=force)
    provider = provider or get_provider()
    work = s.data_dir / "work" / f["sha256"][:16]
    staged = Path(f["staged_path"])
    doc = None
    if staged.suffix.lower() == ".docx":
        doc = docx_native.load(staged, work)
    chosen = choose_route(f, doc, route)
    if chosen == "native":
        if doc is None:
            raise ExtractionError("native route needs a .docx")
        items, answers, calls = _native(provider, f, doc)
    else:
        pages = img.render_pages(staged, s.data_dir / "pages" / f["sha256"][:16])
        text_layer = None
        if doc is not None:  # a Word file sent to vision because its text is garbled
            plain = docx_native.strip_markers(doc.markdown)
            text_layer = plain if len(plain) <= TEXT_LAYER_MAX_CHARS else None
        items, answers, calls = _vision(provider, f, pages, text_layer)
    items = _merge_continuations(items)
    refs_fixed = _harmonize_source_refs(items, f["hints"] or {})
    attached = _attach_answers(items, answers)
    degraded = doc is not None and doc.garble_score > docx_native.GARBLE_THRESHOLD
    exam_meta = {"route": chosen, "provider": provider.name, "calls": calls, "answers_attached": attached,
                 "source_refs_corrected": refs_fixed,
                 "degraded_source": degraded,
                 "answers_total": len(answers),
                 "garble_score": doc.garble_score if doc else None,
                 "garble_detail": doc.garble_detail if doc else None,
                 "images": len(doc.images) if doc else None, "metafiles": doc.metafiles if doc else None,
                 "title": None, "exam_date": document_date(doc, calls, f["hints"] or {})}
    with connect() as conn:
        stats = _store(conn, f, items, exam_meta, s.data_dir / "diagrams" / f["sha256"][:16], force)
        from mathexam.extract.solutions import reapply_cached
        stats["solutions_reapplied"] = reapply_cached(conn, file_id)
        conn.commit()
    from mathexam.index import index_exercises
    try:  # local only (Ollama); if it fails, the worker's hourly pass catches up
        idx = index_exercises(file_id=file_id)
        stats["near_duplicates"] = len(idx["near_duplicates"])
    except Exception as e:  # noqa: BLE001
        log.warning("indexing file %s failed: %s", file_id, e)
    return {"file_id": file_id, "file_name": f["file_name"], "route": chosen, "llm_calls": len(calls),
            "models": sorted({c["model"] for c in calls}), "answers_attached": attached, **stats}


def _claim(file_id: int) -> bool:
    with connect() as conn:
        row = conn.execute("UPDATE source_files SET status = 'extracting' WHERE id = %s AND status = 'staged'"
                           " RETURNING id", (file_id,)).fetchone()
        conn.commit()
    return row is not None


def _release(file_id: int) -> None:
    with connect() as conn:
        conn.execute("UPDATE source_files SET status = 'staged' WHERE id = %s AND status = 'extracting'", (file_id,))
        conn.commit()


def release_stale_claims() -> int:
    """At worker start: files left 'extracting' by a crashed process go back to the queue."""
    with connect() as conn:
        n = conn.execute("UPDATE source_files SET status = 'staged' WHERE status = 'extracting'").rowcount
        conn.commit()
    return n


def process_staged(limit: int | None = None, file_ids: list[int] | None = None) -> dict:
    """Extract staged files one by one. Stops cleanly when the daily LLM budget runs out."""
    from mathexam.extract.solutions import link_solution_files
    with connect() as conn:
        link_solution_files(conn)  # solution files must never be extracted as exercises
        # a solution file waits until its exam is extracted
        sql = ("SELECT f.id FROM source_files f WHERE f.status = 'staged' AND (f.solution_for IS NULL OR EXISTS"
               " (SELECT 1 FROM source_files t WHERE t.id = f.solution_for AND t.status = 'extracted'))")
        params: list = []
        if file_ids:
            sql += " AND f.id = ANY(%s)"
            params.append(file_ids)
        sql += " ORDER BY f.priority, f.id" + (f" LIMIT {int(limit)}" if limit else "")
        ids = [r["id"] for r in conn.execute(sql, params)]
    summary = {"files_extracted": 0, "exercises": 0, "needs_review": 0, "failed": 0, "deferred_budget": 0,
               "skipped_claimed": 0, "files": []}
    provider = get_provider() if ids else None
    for n, fid in enumerate(ids):
        if not _claim(fid):
            summary["skipped_claimed"] += 1  # another process is extracting it, or its status changed
            continue
        try:
            r = extract_file(fid, provider=provider)
            log.info("extracted [%s] %s: %s exercises (%s flagged), route %s, %s request(s)", fid,
                     r["file_name"], r.get("exercises"), r.get("needs_review"), r["route"], r["llm_calls"])
            summary["files_extracted"] += 1
            summary["exercises"] += r["exercises"]
            summary["needs_review"] += r["needs_review"]
            summary["files"].append(r)
        except (BudgetExceeded, ProviderUnavailable) as e:
            _release(fid)  # not the file's fault: back to the queue, try again on a later run
            summary["deferred_budget"] = len(ids) - n
            summary["budget"] = f"{type(e).__name__}: {e}"[:300]
            break
        except Exception as e:  # noqa: BLE001 - record and continue with the next file
            log.exception("extraction failed for file %s", fid)
            with connect() as conn:
                conn.execute("UPDATE source_files SET status = 'failed', error = %s, attempts = attempts + 1"
                             " WHERE id = %s", (f"extraction: {type(e).__name__}: {e}"[:2000], fid))
                conn.commit()
            summary["failed"] += 1
            summary["files"].append({"file_id": fid, "error": f"{type(e).__name__}: {e}"[:300]})
    return summary
