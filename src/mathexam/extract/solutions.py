"""Solution files ("מועד ב קיץ 2026 פתרון.pdf"): linked to their exam, read for solutions only, attached by number.

A solution file repeats the exam's questions, so it is never extracted as exercises (that would duplicate the
bank). Instead:
  1. link_solution_files() pairs it with the exam in the same folder that has the same questionnaire and exam
     date (season, year, moed). A solution file without exactly one such exam is set aside (skipped_excluded).
  2. extract_solutions() waits until that exam is extracted, then asks the LLM for each question's solution in
     two forms - short (final values) and long (worked explanation ending with the final values) - and caches
     the result in source_files.solutions.
  3. attach_solutions() fills the exam's exercises (solution_short / solution_text) by question number, without
     overwriting what is already there. When the exam is extracted again, the cached solutions are re-applied.
"""

from __future__ import annotations

import logging
import posixpath
import re
from pathlib import Path

from psycopg.types.json import Jsonb

from mathexam.config import get_settings
from mathexam.db import connect
from mathexam.extract import docx_native, images as img, prompts
from mathexam.extract.fixups import fix_answer
from mathexam.extract.schema import Answer, SolutionsResult
from mathexam.llm import ImagePart, OutputTruncated, Provider, TextPart, get_provider

log = logging.getLogger(__name__)
SOLUTION_NAME = re.compile(r"(?<![א-ת])(פתרון|פתרונות)(?![א-ת])")
NO_MATCH = "solution file without a matching exam in its folder"
AMBIGUOUS = "solution file matches several exams in its folder"
PAGES_PER_REQUEST = 3


class SolutionError(RuntimeError):
    pass


def is_solution_name(name: str) -> bool:
    return bool(SOLUTION_NAME.search(name or ""))


def _key(hints: dict) -> tuple | None:
    d = hints.get("exam_date") or {}
    if not d.get("year"):
        return None
    return hints.get("bagrut_code"), d.get("season"), d.get("year"), d.get("moed")


def link_solution_files(conn) -> dict:
    """Pair unlinked solution files with their exam. Safe to run any time (it only touches unlinked files)."""
    rows = conn.execute(
        "SELECT f.id, f.file_name, f.hints, f.status, f.skip_reason, f.solution_for, f.staged_path,"
        "       (SELECT rel_path FROM source_file_locations l WHERE l.source_file_id = f.id ORDER BY l.id LIMIT 1)"
        "       AS rel_path"
        "  FROM source_files f"
        " WHERE f.status NOT LIKE 'skipped%%' OR f.skip_reason IN (%s, %s)", (NO_MATCH, AMBIGUOUS)).fetchall()
    exams: dict[tuple, list[int]] = {}
    sols = []
    for r in rows:
        folder = posixpath.dirname(r["rel_path"] or "")
        k = _key(r["hints"] or {})
        if is_solution_name(r["file_name"]):
            sols.append((r, folder, k))
        elif k and not r["status"].startswith("skipped"):
            exams.setdefault((folder, k), []).append(r["id"])
    out = {"linked": 0, "unmatched": 0, "ambiguous": 0}
    for r, folder, k in sols:
        if r["solution_for"]:
            continue
        cands = exams.get((folder, k), []) if k else []
        if len(cands) == 1:
            conn.execute("UPDATE source_files SET solution_for = %s, skip_reason = NULL,"
                         " status = CASE WHEN status LIKE 'skipped%%' THEN"
                         "   (CASE WHEN staged_path IS NULL THEN 'new' ELSE 'staged' END) ELSE status END"
                         " WHERE id = %s", (cands[0], r["id"]))
            out["linked"] += 1
        else:
            reason = AMBIGUOUS if cands else NO_MATCH
            if r["skip_reason"] != reason:
                conn.execute("UPDATE source_files SET status = 'skipped_excluded', skip_reason = %s WHERE id = %s",
                             (reason, r["id"]))
            out["ambiguous" if cands else "unmatched"] += 1
    conn.commit()
    return out


# ---------------------------------------------------------------- reading a solution file
def _merge(items: list[Answer]) -> list[dict]:
    """Join consecutive parts of the same question (a solution that runs across page batches)."""
    out: list[dict] = []
    for a in items:
        qno = str(a.question_no).strip().rstrip(".")
        if not qno:
            continue
        if out and out[-1]["question_no"] == qno:
            prev = out[-1]
            for k in ("short", "long"):
                v = getattr(a, k)
                if v and v not in (prev[k] or ""):
                    prev[k] = f"{prev[k]}\n{v}".strip() if prev[k] else v
        else:
            out.append({"question_no": qno, "short": a.short, "long": a.long})
    return out


def _read(provider: Provider, f: dict, exam_numbers: list[str]) -> tuple[list[dict], list[dict]]:
    s = get_settings()
    staged = Path(f["staged_path"])
    header = (f"FILE: {f['file_name']}\nTHE EXAM'S QUESTION NUMBERS: {', '.join(exam_numbers) or 'unknown'}")
    found: list[Answer] = []
    calls: list[dict] = []

    def ask(parts: list, label: str) -> None:
        result, meta = provider.generate(parts, SolutionsResult, prompts.SOLUTIONS_SYSTEM)
        found.extend(fix_answer(a) for a in result.solutions)
        calls.append({**meta, "part": label, "solutions": len(result.solutions)})

    doc = docx_native.load(staged, s.data_dir / "work" / f["sha256"][:16]) if staged.suffix.lower() == ".docx" else None
    if doc is not None and doc.garble_score <= docx_native.GARBLE_THRESHOLD:
        chunks = docx_native.chunks(doc)
        for ch in chunks:
            ask([TextPart(prompts.SOLUTIONS_TEXT_MODE), TextPart(f"{header}\nPART: {ch.index} of {len(chunks)}"),
                 TextPart(docx_native.strip_markers(ch.text))], f"chunk {ch.index}")
        return _merge(found), calls

    pages = img.render_pages(staged, s.data_dir / "pages" / f["sha256"][:16])

    def batch(nums: list[int]) -> None:
        parts = [TextPart(prompts.SOLUTIONS_MODE), TextPart(f"{header}\nPAGES: {nums[0]}-{nums[-1]} of {len(pages)}")]
        for n in nums:
            if prepared := img.llm_png(pages[n - 1]):
                parts += [TextPart(f"[PAGE {n}]"), ImagePart(prepared[0])]
        try:
            ask(parts, f"pages {nums[0]}-{nums[-1]}")
        except OutputTruncated:
            if len(nums) == 1:
                raise
            for n in nums:
                batch([n])

    for i in range(1, len(pages) + 1, PAGES_PER_REQUEST):
        batch(list(range(i, min(i + PAGES_PER_REQUEST - 1, len(pages)) + 1)))
    return _merge(found), calls


# ---------------------------------------------------------------- attaching
def attach_solutions(conn, exam_file_id: int, solutions: list[dict]) -> dict:
    """Fill solution_short / solution_text of the exam's exercises by question number (never overwrites)."""
    stats = {"attached": 0, "unmatched": []}
    for sol in solutions or []:
        rows = conn.execute("SELECT id FROM exercises WHERE source_file_id = %s AND trim(source_question_no) = %s",
                            (exam_file_id, sol["question_no"])).fetchall()
        if len(rows) != 1:
            stats["unmatched"].append(sol["question_no"])
            continue
        n = conn.execute(
            "UPDATE exercises SET solution_short = coalesce(nullif(solution_short, ''), %s::text),"
            " solution_text = coalesce(nullif(solution_text, ''), %s::text)"
            " WHERE id = %s AND ((coalesce(solution_short, '') = '' AND %s::text IS NOT NULL)"
            "   OR (coalesce(solution_text, '') = '' AND %s::text IS NOT NULL))",
            (sol.get("short"), sol.get("long"), rows[0]["id"], sol.get("short"), sol.get("long"))).rowcount
        stats["attached"] += n
    return stats


def reapply_cached(conn, exam_file_id: int) -> int:
    """After an exam is (re-)extracted: attach the solutions already read from its solution files."""
    total = 0
    for r in conn.execute("SELECT solutions FROM source_files WHERE solution_for = %s"
                          " AND jsonb_typeof(solutions) = 'array' ORDER BY id", (exam_file_id,)).fetchall():
        total += attach_solutions(conn, exam_file_id, r["solutions"])["attached"]
    return total


def extract_solutions(file_id: int, *, provider: Provider | None = None, force: bool = False) -> dict:
    """Read one linked solution file and attach its solutions to the exam's exercises."""
    with connect() as conn:
        f = conn.execute("SELECT id, sha256, file_name, staged_path, solution_for FROM source_files WHERE id = %s",
                         (file_id,)).fetchone()
        if f is None or not f["solution_for"]:
            raise SolutionError(f"file {file_id} is not a linked solution file")
        exam = conn.execute("SELECT id, file_name, status FROM source_files WHERE id = %s",
                            (f["solution_for"],)).fetchone()
        if exam["status"] != "extracted":
            raise SolutionError(f"its exam #{exam['id']} ({exam['file_name']}) isn't extracted yet")
        ex = conn.execute("SELECT source_question_no AS q, (coalesce(solution_short, '') = ''"
                          " OR coalesce(solution_text, '') = '') AS missing FROM exercises"
                          " WHERE source_file_id = %s ORDER BY ordinal", (exam["id"],)).fetchall()
    numbers = [r["q"] for r in ex if r["q"]]
    summary = {"file_id": file_id, "file_name": f["file_name"], "exam_file_id": exam["id"],
               "exam_file_name": exam["file_name"], "route": "solutions", "llm_calls": 0, "exercises": 0,
               "needs_review": 0}
    if not force and ex and not any(r["missing"] for r in ex):
        with connect() as conn:  # another solution file already filled everything: save the quota
            conn.execute("UPDATE source_files SET status = 'extracted', error = NULL, solutions = %s WHERE id = %s",
                         (Jsonb({"skipped": "the exam's exercises already have both solution forms"}), file_id))
            conn.commit()
        return {**summary, "skipped": "exam already has solutions"}
    solutions, calls = _read(provider or get_provider(), f, numbers)
    with connect() as conn:
        conn.execute("UPDATE source_files SET status = 'extracted', error = NULL, solutions = %s WHERE id = %s",
                     (Jsonb(solutions), file_id))
        stats = attach_solutions(conn, exam["id"], solutions)
        conn.commit()
    log.info("solutions %s -> exam %s: %s read, %s attached, unmatched %s", f["file_name"], exam["file_name"],
             len(solutions), stats["attached"], stats["unmatched"])
    return {**summary, "llm_calls": len(calls), "models": sorted({c.get("model", "") for c in calls}),
            "solutions_read": len(solutions), **stats}
