"""Phase 5: compile approved exercises into exam files (MCP `compile_rtl_word_exam`).

Writes the exam, plus optionally an answer key and a version B (questions shuffled), under /data/exports.
Never overwrites an earlier export: an existing name gets a _2, _3... suffix.
"""

from __future__ import annotations

import random
import shutil
import subprocess
import tempfile
from datetime import datetime
from pathlib import Path

from psycopg.types.json import Jsonb

from mathexam.config import get_settings
from mathexam.db import connect
from mathexam.docx_builder import build_exam_docx
from mathexam.review import host_path


class CompileError(ValueError):
    pass


def _exports_dir() -> Path:
    return get_settings().data_dir / "exports"


def _free_path(path: Path) -> Path:
    if not path.exists():
        return path
    for i in range(2, 1000):
        cand = path.with_name(f"{path.stem}_{i}{path.suffix}")
        if not cand.exists():
            return cand
    raise CompileError(f"too many exports named {path.name}")


def _resolve_output(output_path: str | None) -> Path:
    root = _exports_dir()
    if not output_path:
        return _free_path(root / f"exam_{datetime.now():%Y%m%d_%H%M}.docx")
    p = Path(output_path)
    if not p.is_absolute():
        p = root / p
    if p.suffix.lower() != ".docx":
        p = p.with_suffix(".docx")
    try:
        p.resolve().relative_to(root.resolve())
    except ValueError as e:
        raise CompileError(f"output_path must be under {root}") from e
    return _free_path(p)


def _keyed(d: dict | None) -> dict[int, object]:
    """JSON object keys arrive as strings; exercise IDs are ints."""
    return {int(k): v for k, v in (d or {}).items()}


def load_questions(exercise_ids: list[int], allow_unapproved: bool = False) -> list[dict]:
    with connect() as conn:
        rows = conn.execute(
            "SELECT id, hebrew_latex_text, solution_text, solution_short, sub_points, total_points, status"
            " FROM exercises WHERE id = ANY(%s)", (exercise_ids,)).fetchall()
        diagrams = conn.execute(
            "SELECT exercise_id, file_path, width_px, height_px FROM diagrams"
            " WHERE exercise_id = ANY(%s) ORDER BY exercise_id, ordinal, id", (exercise_ids,)).fetchall()
    by_id = {r["id"]: dict(r, diagrams=[]) for r in rows}
    missing = [i for i in exercise_ids if i not in by_id]
    if missing:
        raise CompileError(f"exercises not found: {missing}")
    not_approved = [i for i in exercise_ids if by_id[i]["status"] != "approved"]
    if not_approved and not allow_unapproved:
        raise CompileError(f"exercises not approved: {not_approved} (review them first, or pass "
                           "options.allow_unapproved=true for a draft)")
    for d in diagrams:
        by_id[d["exercise_id"]]["diagrams"].append(dict(d))
    return [by_id[i] for i in exercise_ids]


def _sub_points(q: dict, points: int | None, override: dict | None) -> dict[str, int] | None:
    if override:
        return {str(k): int(v) for k, v in override.items()}
    stored = {s["label"]: s["points"] for s in (q.get("sub_points") or []) if s.get("points")}
    if not stored:
        return None
    # Stored sub-points belong to the source's total; only show them when they still add up.
    if points is not None and sum(stored.values()) != points:
        return None
    return stored


def render_preview(docx: Path, pages: int = 2, dpi: int = 90) -> list[str]:
    """LibreOffice -> PDF -> PNG of the first pages, under /data/exports/preview/<stem>/ (for a visual check)."""
    import pymupdf

    out_dir = docx.parent / "preview" / docx.stem
    out_dir.mkdir(parents=True, exist_ok=True)
    with tempfile.TemporaryDirectory() as tmp:
        subprocess.run(["soffice", "--headless", "--convert-to", "pdf", "--outdir", tmp, str(docx)],
                       check=True, capture_output=True, timeout=180, env={"HOME": tmp, "PATH": "/usr/bin:/bin"})
        pdf = Path(tmp) / f"{docx.stem}.pdf"
        shutil.copy(pdf, out_dir / pdf.name)
        doc = pymupdf.open(pdf)
        paths = []
        for i in range(min(pages, doc.page_count)):
            png = out_dir / f"page{i + 1}.png"
            doc[i].get_pixmap(dpi=dpi).save(png)
            paths.append(str(png))
    return paths


def compile_exam(exercise_ids: list[int], header_info: dict | None = None, output_path: str | None = None,
                 options: dict | None = None) -> dict:
    if not exercise_ids:
        raise CompileError("exercise_ids is empty")
    if len(set(exercise_ids)) != len(exercise_ids):
        raise CompileError("exercise_ids has repeats")
    header = dict(header_info or {})
    opts = {"answer_key": False, "version_b": False, "allow_unapproved": False, "one_per_page": False,
            "preview": False,
            **(options or {})}
    points = _keyed(header.pop("points_per_question", None))
    sub_override = _keyed(header.pop("sub_points", None))
    unknown = (set(points) | set(sub_override)) - set(exercise_ids)
    if unknown:
        raise CompileError(f"points given for exercises not in the exam: {sorted(unknown)}")

    questions = load_questions(exercise_ids, opts["allow_unapproved"])
    for q in questions:
        q["points"] = int(points[q["id"]]) if q["id"] in points else None
        q["sub_points"] = _sub_points(q, q["points"], sub_override.get(q["id"]))
        if sub_override.get(q["id"]) and q["points"] is not None and sum(q["sub_points"].values()) != q["points"]:
            raise CompileError(f"sub-points of exercise {q['id']} add up to {sum(q['sub_points'].values())},"
                               f" not {q['points']}")

    main = _resolve_output(output_path)
    files: list[dict] = []
    failed: list[dict] = []
    equations = 0

    def build(path: Path, qs: list[dict], hdr: dict, kind: str, answer_key: bool = False):
        nonlocal equations
        stats = build_exam_docx(qs, hdr, path, answer_key=answer_key, one_per_page=opts["one_per_page"],
                                answer_key_form=opts.get("answer_key_form", "both"))
        equations += stats.equations
        failed.extend({**f, "file": kind} for f in stats.failed)
        files.append({"kind": kind, "path": str(path), "windows_path": host_path(path),
                      "order": [q["id"] for q in qs], "failed_equations": len(stats.failed)})

    build(main, questions, header, "exam")
    if opts["answer_key"]:
        build(_free_path(main.with_name(f"{main.stem}_answers.docx")), questions, header, "answers", True)
    if opts["version_b"]:
        if len(questions) < 2:
            raise CompileError("version B needs at least 2 questions")
        rng = random.Random(opts.get("seed", sum(exercise_ids)))
        shuffled = questions[:]
        while [q["id"] for q in shuffled] == exercise_ids:
            rng.shuffle(shuffled)
        hdr_b = {**header, "title": f"{header.get('title') or 'מבחן במתמטיקה'} – גרסה ב'"}
        build(_free_path(main.with_name(f"{main.stem}_B.docx")), shuffled, hdr_b, "version_b")
        if opts["answer_key"]:
            build(_free_path(main.with_name(f"{main.stem}_B_answers.docx")), shuffled, hdr_b,
                  "version_b_answers", True)

    total = sum(q["points"] for q in questions if q["points"] is not None)
    warnings = []
    if points and len(points) < len(questions):
        warnings.append("points were given for only some questions")
    if points and total != 100:
        warnings.append(f"points add up to {total}, not 100")
    missing_solutions = [q["id"] for q in questions
                         if not ((q.get("solution_text") or "").strip() or (q.get("solution_short") or "").strip())]
    if opts["answer_key"] and missing_solutions:
        warnings.append(f"no stored solution for exercises {missing_solutions}")
    not_approved = [q["id"] for q in questions if q["status"] != "approved"]
    if not_approved:
        warnings.append(f"draft: includes unapproved exercises {not_approved}")

    with connect() as conn:
        export_id = conn.execute(
            "INSERT INTO exports (output_path, exercise_ids, header_info, options, failed_equations)"
            " VALUES (%s, %s, %s, %s, %s) RETURNING id",
            (str(main), exercise_ids, Jsonb({**(header_info or {})}),
             Jsonb({**opts, "files": [f["path"] for f in files]}), len(failed))).fetchone()["id"]
        conn.commit()

    preview = None
    if opts["preview"]:
        try:
            preview = [host_path(p) for p in render_preview(main)]
        except Exception as e:  # noqa: BLE001 - the export itself succeeded
            warnings.append(f"preview failed: {type(e).__name__}: {e}"[:200])

    return {"export_id": export_id, "preview_pages": preview, "output_path": str(main), "windows_path": host_path(main), "files": files,
            "questions": len(questions), "total_points": total if points else None, "equations": equations,
            "failed_equations": len(failed), "failed": failed[:20], "warnings": warnings}
