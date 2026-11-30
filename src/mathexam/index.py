"""Phase 3: tag normalization, search vectors (bge-m3) and near-duplicate detection for stored exercises.

Runs after every extraction and on the worker's hourly pass (backfill), and on demand:
    python -m mathexam index [--file-id N] [--force] [--no-retag]
Nothing here uses the LLM quota.
"""

from __future__ import annotations

import logging
import re
from collections import Counter
from difflib import SequenceMatcher

import numpy as np

from mathexam import embeddings
from mathexam.db import connect
from mathexam.extract import latex, normalize

log = logging.getLogger(__name__)

NEAR_DUP_COSINE = 0.95   # vector similarity of the Hebrew text + topics
NEAR_DUP_MATH = 0.85     # similarity of the math and numbers: same wording with other numbers is not a duplicate
SHORT_PLAIN = 40         # below this, the text is mostly formulas: embed it with its LaTeX
BATCH = 16
DUP_NOTE = "near-duplicate of #"


# ------------------------------------------------------------------ review notes
def split_notes(notes: str | None) -> list[str]:
    return [n for n in (notes or "").split("; ") if n]


def join_notes(items: list[str]) -> str | None:
    seen: list[str] = []
    for n in items:
        if n not in seen:
            seen.append(n)
    return "; ".join(seen) or None


# ------------------------------------------------------------------ text helpers
def embedding_text(text: str, plain: str | None, topics: list[str], domain: str | None) -> str:
    body = plain if plain and len(plain) >= SHORT_PLAIN else text
    tags = [t for t in [normalize.DOMAIN_LABELS.get(domain or ""), *topics] if t]
    return body + ("\nנושאים: " + ", ".join(tags) if tags else "")


def math_signature(text: str) -> str:
    """The math segments, whitespace and spacing/sizing commands removed."""
    segs = "".join(latex.math_segments(text))
    return re.sub(r"\\(left|right|,|;|!|quad|qquad)|\s+", "", segs)


def _numbers(text: str) -> Counter:
    return Counter(re.findall(r"\d+(?:[.,]\d+)?", text.replace(",", ".")))


def math_similarity(a: str, b: str) -> float:
    """min(similarity of the formulas, overlap of all numbers in the text): the same wording with other
    numbers is a different exercise."""
    na, nb = _numbers(a), _numbers(b)
    union = sum((na | nb).values())
    numbers = sum((na & nb).values()) / union if union else 1.0
    sa, sb = math_signature(a), math_signature(b)
    formulas = 1.0 if sa == sb else SequenceMatcher(None, sa, sb, autojunk=False).ratio()
    return min(numbers, formulas)


# ------------------------------------------------------------------ steps
def _scope(ids: list[int] | None, file_id: int | None) -> tuple[str, list]:
    where, params = [], []
    if ids:
        where.append("e.id = ANY(%s)")
        params.append(ids)
    if file_id is not None:
        where.append("e.source_file_id = %s")
        params.append(file_id)
    return (" AND " + " AND ".join(where)) if where else "", params


def retag(conn, ids: list[int] | None = None, file_id: int | None = None) -> int:
    """Re-apply the curriculum rules to stored tags (skips tags_locked). Returns the number of rows changed."""
    ref = normalize.load_ref_bagrut(conn)
    extra, params = _scope(ids, file_id)
    rows = conn.execute(
        "SELECT e.id, e.grade, e.level, e.bagrut_code, e.domain, e.topics, e.difficulty, e.metadata_notes,"
        "       e.needs_review, f.hints FROM exercises e JOIN source_files f ON f.id = e.source_file_id"
        f" WHERE NOT e.tags_locked{extra} ORDER BY e.id", params).fetchall()
    changed = 0
    for r in rows:
        fields, reasons = normalize.resolve(dict(r), r["hints"] or {}, ref)
        kept = [n for n in split_notes(r["metadata_notes"]) if not n.startswith(normalize.TAG_REASON_PREFIXES)]
        notes = join_notes(kept + reasons)
        new = {**fields, "metadata_notes": notes, "needs_review": bool(notes)}
        if all(r[k] == v for k, v in new.items()):
            continue
        conn.execute(
            "UPDATE exercises SET grade = %(grade)s, level = %(level)s, bagrut_code = %(bagrut_code)s,"
            " domain = %(domain)s, topics = %(topics)s, difficulty = %(difficulty)s,"
            " metadata_notes = %(metadata_notes)s, needs_review = %(needs_review)s WHERE id = %(id)s",
            {**new, "id": r["id"]})
        changed += 1
    return changed


def embed_pending(conn, ids: list[int] | None = None, file_id: int | None = None, force: bool = False) -> list[int]:
    """Build vectors for exercises without one (or all in scope with force). Commits per batch."""
    extra, params = _scope(ids, file_id)
    rows = conn.execute(
        "SELECT e.id, e.hebrew_latex_text, e.plain_text, e.topics, e.domain FROM exercises e"
        f" WHERE {'true' if force else 'e.embedding IS NULL'}{extra} ORDER BY e.id", params).fetchall()
    done: list[int] = []
    for i in range(0, len(rows), BATCH):
        batch = rows[i:i + BATCH]
        plains = [r["plain_text"] or latex.plain_text(r["hebrew_latex_text"]) for r in batch]
        vectors = embeddings.embed([embedding_text(r["hebrew_latex_text"], p, r["topics"], r["domain"])
                                    for r, p in zip(batch, plains)])
        for r, p, v in zip(batch, plains, vectors):
            conn.execute("UPDATE exercises SET embedding = %s, plain_text = %s WHERE id = %s",
                         (np.asarray(v, dtype=np.float32), p, r["id"]))
            done.append(r["id"])
        conn.commit()
    return done


def near_duplicates(conn, ids: list[int]) -> list[dict]:
    """Flag each exercise that repeats an earlier or approved one (cosine >= 0.95 and the same math).

    Sets near_duplicate_of (pointing at the canonical exercise), near_duplicate_score and a review note.
    Status is left to the reviewer. An automatic flag that no longer holds is cleared.
    """
    found = []
    for ex_id in sorted(ids):
        row = conn.execute("SELECT id, status, hebrew_latex_text, embedding, near_duplicate_of, metadata_notes"
                           " FROM exercises WHERE id = %s", (ex_id,)).fetchone()
        if row is None or row["embedding"] is None or row["status"] != "pending_review":
            continue
        cands = conn.execute(
            "SELECT id, hebrew_latex_text, near_duplicate_of, 1 - (embedding <=> %s) AS cos FROM exercises"
            " WHERE id <> %s AND embedding IS NOT NULL AND status NOT IN ('rejected', 'duplicate')"
            "   AND (status = 'approved' OR id < %s)"
            " ORDER BY embedding <=> %s LIMIT 5",
            (row["embedding"], ex_id, ex_id, row["embedding"])).fetchall()
        match = None
        for c in cands:
            if c["cos"] < NEAR_DUP_COSINE:
                break
            ms = math_similarity(row["hebrew_latex_text"], c["hebrew_latex_text"])
            if ms >= NEAR_DUP_MATH:
                match = {"of": c["near_duplicate_of"] or c["id"], "cos": float(c["cos"]), "math": ms}
                break
        notes = [n for n in split_notes(row["metadata_notes"]) if not n.startswith(DUP_NOTE)]
        if match:
            notes.append(f"{DUP_NOTE}{match['of']} (cosine {match['cos']:.3f}, math {match['math']:.2f})")
            found.append({"exercise_id": ex_id, "near_duplicate_of": match["of"], "cosine": round(match["cos"], 3)})
        elif row["near_duplicate_of"] is None:
            continue
        joined = join_notes(notes)
        conn.execute("UPDATE exercises SET near_duplicate_of = %s, near_duplicate_score = %s,"
                     " metadata_notes = %s, needs_review = %s WHERE id = %s",
                     (match["of"] if match else None, match["cos"] if match else None, joined, bool(joined), ex_id))
    conn.commit()
    return found


def index_exercises(ids: list[int] | None = None, file_id: int | None = None, *, force: bool = False,
                    do_retag: bool = True) -> dict:
    """Retag, embed what's missing (or everything in scope with force), then check near-duplicates."""
    with connect() as conn:
        retagged = retag(conn, ids, file_id) if do_retag else 0
        conn.commit()
        embedded = embed_pending(conn, ids, file_id, force)
        dups = near_duplicates(conn, embedded)
    return {"retagged": retagged, "embedded": len(embedded), "near_duplicates": dups}
