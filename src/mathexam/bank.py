"""Writing single exercises outside the automatic pipeline (MCP `upsert_exercise_db`).

Used by the math-vision-extractor agent for exercises it transcribed or corrected itself. The same rules
as the pipeline apply: tags are normalized to the taxonomy, LaTeX is validated, the result is
pending_review, and the exercise is indexed (vector + near-duplicate check) right away.
"""

from __future__ import annotations

import logging
from pathlib import Path

from PIL import Image
from psycopg.types.json import Jsonb

from mathexam.db import connect
from mathexam.extract import images as img, latex, normalize

log = logging.getLogger(__name__)

METHODS = {"docx_native", "vision_gemini", "vision_claude", "vision_ollama", "manual"}
KINDS = {"diagram", "graph", "table", "question_image", "other"}
FIELDS = ("ordinal", "source_question_no", "source_page", "source_ref", "grade", "level", "bagrut_code", "domain",
          "topics", "difficulty", "sub_points", "total_points", "solution_text", "solution_short")


class UpsertError(ValueError):
    pass


def _diagram_rows(diagrams: list[dict]) -> list[dict]:
    rows = []
    for k, d in enumerate(diagrams, start=1):
        path = Path(d.get("file_path") or "")
        if not path.is_file():
            raise UpsertError(f"diagram {k}: file not found: {path}")
        bbox = d.get("bbox")
        if bbox is not None and not img.valid_bbox(bbox):
            raise UpsertError(f"diagram {k}: invalid bbox {bbox}")
        with Image.open(path) as im:
            w, h = im.size
        rows.append({"ordinal": k, "file_path": str(path), "origin": "crop" if bbox or d.get("origin") == "crop"
                     else "docx_media", "source_page": d.get("source_page"), "bbox": bbox, "width_px": w,
                     "height_px": h, "kind": d.get("kind") if d.get("kind") in KINDS else "diagram"})
    return rows


def upsert_exercise(*, source_file_id: int, hebrew_latex_text: str, exercise_id: int | None = None,
                    diagrams: list[dict] | None = None, extraction_method: str = "vision_claude",
                    confidence: float | None = None, notes: str | None = None, **fields) -> dict:
    """Insert a new exercise, or replace one (exercise_id). Fields left as None keep their stored value."""
    unknown = set(fields) - set(FIELDS)
    if unknown:
        raise UpsertError(f"unknown field(s): {', '.join(sorted(unknown))}")
    if extraction_method not in METHODS:
        raise UpsertError(f"extraction_method must be one of {sorted(METHODS)}")
    text = (hebrew_latex_text or "").strip()
    if not text:
        raise UpsertError("hebrew_latex_text is empty")
    diagram_rows = _diagram_rows(diagrams) if diagrams is not None else None

    with connect() as conn:
        f = conn.execute("SELECT id, hints FROM source_files WHERE id = %s", (source_file_id,)).fetchone()
        if f is None:
            raise UpsertError(f"source file {source_file_id} not found")
        old: dict = {}
        if exercise_id is not None:
            old = conn.execute("SELECT * FROM exercises WHERE id = %s", (exercise_id,)).fetchone()
            if old is None:
                raise UpsertError(f"exercise {exercise_id} not found")
            if old["source_file_id"] != source_file_id:
                raise UpsertError(f"exercise {exercise_id} belongs to source file {old['source_file_id']}")
        merged = {k: (fields.get(k) if fields.get(k) is not None else old.get(k)) for k in FIELDS}
        if old.get("tags_locked"):  # a reviewer fixed these tags: keep them
            merged.update({k: old[k] for k in ("grade", "level", "bagrut_code", "domain", "topics", "difficulty")})
            tags, reasons = {k: merged[k] for k in ("grade", "level", "bagrut_code", "domain", "topics",
                                                    "difficulty")}, []
        else:
            tags, reasons = normalize.resolve(merged, f["hints"] or {}, normalize.load_ref_bagrut(conn))
        check = latex.validate(text)
        if not check["ok"]:
            reasons.append(f"{len(check['invalid'])} invalid LaTeX segment(s)"
                           + (", unpaired $" if check["unpaired_dollar"] else ""))
        sub_points = merged["sub_points"]
        meta = {"route": "manual", "method": extraction_method, "latex": check, "llm_notes": notes,
                "confidence": confidence}
        values = {
            **{k: merged[k] for k in ("ordinal", "source_question_no", "source_page", "source_ref", "total_points",
                                      "solution_text", "solution_short")},
            **tags,
            "sub_points": Jsonb(sub_points) if sub_points is not None else None,
            "hebrew_latex_text": text, "plain_text": latex.plain_text(text),
            "metadata_notes": "; ".join(reasons) or None, "needs_review": bool(reasons),
            "extraction_method": extraction_method, "extraction_confidence": confidence,
            "extraction_meta": Jsonb(meta), "source_file_id": source_file_id,
        }
        if exercise_id is None:
            exam = conn.execute("SELECT id FROM exams WHERE source_file_id = %s", (source_file_id,)).fetchone()
            values["exam_id"] = exam["id"] if exam else None
            if values["ordinal"] is None:
                values["ordinal"] = conn.execute("SELECT coalesce(max(ordinal), 0) + 1 AS n FROM exercises"
                                                 " WHERE source_file_id = %s", (source_file_id,)).fetchone()["n"]
            cols = list(values)
            exercise_id = conn.execute(
                f"INSERT INTO exercises ({', '.join(cols)}, diagram_count, status)"
                f" VALUES ({', '.join('%(' + c + ')s' for c in cols)}, 0, 'pending_review') RETURNING id",
                values).fetchone()["id"]
            action = "inserted"
        else:
            # a changed exercise goes back to review; the trigger clears the stale vector
            sets = ", ".join(f"{c} = %({c})s" for c in values)
            conn.execute(f"UPDATE exercises SET {sets}, status = 'pending_review', embedding = NULL"
                         " WHERE id = %(id)s", {**values, "id": exercise_id})
            action = "updated"
        if diagram_rows is not None:
            conn.execute("DELETE FROM diagrams WHERE exercise_id = %s", (exercise_id,))
            for d in diagram_rows:
                conn.execute(
                    "INSERT INTO diagrams (exercise_id, ordinal, file_path, origin, source_page, bbox, width_px,"
                    " height_px, kind) VALUES (%s,%s,%s,%s,%s,%s,%s,%s,%s)",
                    (exercise_id, d["ordinal"], d["file_path"], d["origin"], d["source_page"], d["bbox"],
                     d["width_px"], d["height_px"], d["kind"]))
            conn.execute("UPDATE exercises SET diagram_count = %s WHERE id = %s", (len(diagram_rows), exercise_id))
        conn.commit()

    from mathexam.index import index_exercises
    try:
        indexed = index_exercises(ids=[exercise_id], do_retag=False)
    except Exception as e:  # noqa: BLE001 - the row is saved; the hourly pass will embed it
        log.warning("indexing exercise %s failed: %s", exercise_id, e)
        indexed = {"error": f"{type(e).__name__}: {e}"[:200]}
    with connect() as conn:
        row = conn.execute("SELECT id, status, needs_review, metadata_notes, near_duplicate_of, grade, level,"
                           " bagrut_code, domain, topics, diagram_count FROM exercises WHERE id = %s",
                           (exercise_id,)).fetchone()
    return {"action": action, **row, "latex": check, "indexing": indexed}
