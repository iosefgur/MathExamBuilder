"""Phase 6: hybrid exercise search (MCP `hybrid_exercise_search`).

SQL filters first, then up to four rankings over the filtered rows, merged with reciprocal rank fusion
(RRF, k=60):
  vector  - bge-m3 cosine distance to the query (skipped with a warning when Ollama is down)
  trigram - pg_trgm word_similarity of the query against the LaTeX-free text
  fts     - full-text match ('simple' config, any query word)
  topics  - how many query words / requested topics appear in the exercise's topic tags or keywords
            (keywords = library folder names such as "שאלון 173", and the exam date such as "קיץ 2023")
Near-duplicates collapse onto their canonical exercise when both match.
"""

from __future__ import annotations

import re

from mathexam import embeddings
from mathexam.db import connect
from mathexam.extract import normalize

RRF_K = 60
CANDIDATES = 100          # rows taken from each ranking before fusion
MIN_TRGM = 0.25           # word_similarity below this is noise
STATUSES = {"approved", "pending_review", "needs_reextract", "any"}
HEB_GRADES = {"ז": 7, "ח": 8, "ט": 9, "י": 10, "יא": 11, "יב": 12}
_STOP = {"של", "על", "עם", "את", "או", "גם", "כל", "לא", "יש", "זה", "מבחן", "שאלות", "תרגילים", "בנושא",
         "כיתה", 'יח"ל'}


class SearchError(ValueError):
    pass


def _grade(v) -> int | None:
    if v is None or v == "":
        return None
    g = normalize.grade(v)
    if g is None:
        g = HEB_GRADES.get(str(v).strip().strip("'\"׳״").replace("'", "").replace("״", ""))
    if g is None:
        raise SearchError(f"grade {v!r} is not 7-12 (or ז-יב)")
    return g


def _as_list(v) -> list:
    if v is None or v == "" or v == []:
        return []
    return list(v) if isinstance(v, (list, tuple, set)) else [v]


def _norm_list(values, fn, what: str) -> list:
    out = []
    for v in _as_list(values):
        n = fn(v)
        if n is None:
            raise SearchError(f"unknown {what} {v!r}")
        out.append(n)
    return out


SEASONS = {"קיץ": "קיץ", "חורף": "חורף", "אביב": "אביב", "סתיו": "סתיו",
           "summer": "קיץ", "winter": "חורף", "spring": "אביב", "autumn": "סתיו", "fall": "סתיו"}


def _year(v) -> int | None:
    try:
        y = int(str(v).strip())
    except ValueError:
        return None
    return y if 1980 <= y <= 2100 else None


def _season(v) -> str | None:
    return SEASONS.get(str(v).strip().lower())


def _query_words(q: str) -> list[str]:
    words = re.findall(r"[\w\"'״׳-]+", q)
    return [w for w in words if len(w) > 1 and w not in _STOP]


def build_filters(*, grade=None, level=None, domain=None, bagrut_code=None, difficulty=None,
                  has_diagram: bool | None = None, status: str = "approved", source_type=None,
                  exclude_ids: list[int] | None = None, source_file_id=None,
                  has_solution: bool | None = None,
                  require_topics: list[str] | None = None, keywords=None, exam_year=None,
                  exam_season=None) -> tuple[list[str], dict, dict]:
    """WHERE clauses + params, and the normalized filters (echoed back so the caller sees what was used)."""
    if status not in STATUSES:
        raise SearchError(f"status must be one of {sorted(STATUSES)}")
    f = {
        "grade": _grade(grade),
        "level": _norm_list(level, normalize.level, "level"),
        "domain": _norm_list(domain, normalize.domain, "domain"),
        "bagrut_code": _norm_list(bagrut_code, normalize.bagrut, "bagrut_code"),
        "difficulty": _norm_list(difficulty, normalize.difficulty, "difficulty"),
        "source_type": [str(s).upper() for s in _as_list(source_type)],
        "has_diagram": has_diagram, "status": status,
        "source_file_id": [int(i) for i in _as_list(source_file_id)], "has_solution": has_solution,
        "require_topics": [t.strip() for t in _as_list(require_topics) if str(t).strip()],
        "keywords": [str(k).strip() for k in _as_list(keywords) if str(k).strip()],
        "exam_year": _norm_list(exam_year, _year, "exam_year"),
        "exam_season": _norm_list(exam_season, _season, "exam_season"),
    }
    bad = set(f["source_type"]) - normalize.SOURCE_TYPES
    if bad:
        raise SearchError(f"unknown source_type {sorted(bad)}")
    where = ["e.status = %(status)s" if status != "any" else "e.status NOT IN ('duplicate', 'rejected')"]
    params: dict = {"status": status}
    if f["grade"] is not None:
        where.append("e.grade = %(grade)s")
        params["grade"] = f["grade"]
    for key in ("level", "domain", "bagrut_code", "difficulty"):
        if f[key]:
            where.append(f"e.{key} = ANY(%({key})s)")
            params[key] = f[key]
    if f["source_type"]:
        where.append("x.source_type = ANY(%(source_type)s)")
        params["source_type"] = f["source_type"]
    if has_diagram is True:
        where.append("e.diagram_count > 0")
    elif has_diagram is False:
        where.append("e.diagram_count = 0")
    if f["source_file_id"]:
        where.append("e.source_file_id = ANY(%(source_file_id)s)")
        params["source_file_id"] = f["source_file_id"]
    if has_solution is True:
        where.append("coalesce(e.solution_text, e.solution_short, '') <> ''")
    elif has_solution is False:
        where.append("coalesce(e.solution_text, e.solution_short, '') = ''")
    if f["require_topics"]:
        where.append("e.topics && %(require_topics)s::text[]")
        params["require_topics"] = f["require_topics"]
    if f["keywords"]:  # any of them; a keyword matches exactly or as part of a stored keyword
        where.append("EXISTS (SELECT 1 FROM unnest(e.keywords) k WHERE k ILIKE ANY(%(kw_like)s))")
        params["kw_like"] = [f"%{k}%" for k in f["keywords"]]
    if f["exam_year"]:
        where.append("e.exam_year = ANY(%(exam_year)s)")
        params["exam_year"] = f["exam_year"]
    if f["exam_season"]:
        where.append("e.exam_season = ANY(%(exam_season)s)")
        params["exam_season"] = f["exam_season"]
    if exclude_ids:
        where.append("NOT (e.id = ANY(%(exclude)s))")
        params["exclude"] = [int(i) for i in exclude_ids]
    return where, params, {k: v for k, v in f.items() if v not in (None, [])}


def _rrf(rankings: dict[str, list[int]]) -> dict[int, dict]:
    fused: dict[int, dict] = {}
    for name, ids in rankings.items():
        for rank, i in enumerate(ids, 1):
            e = fused.setdefault(i, {"score": 0.0, "matched_by": {}})
            e["score"] += 1.0 / (RRF_K + rank)
            e["matched_by"][name] = rank
    return fused


def _snippet(text: str, n: int = 220) -> str:
    t = re.sub(r"\n\s*\|.*", " [טבלה]", text, count=1)  # don't spend the snippet on a table
    t = re.sub(r"\n(\s*\|.*)", "", t)
    t = re.sub(r"\s*\n\s*", " / ", t).strip()
    return t if len(t) <= n else t[:n].rsplit(" ", 1)[0] + " …"


def hybrid_exercise_search(query_text: str = "", grade=None, level=None, domain=None, bagrut_code=None,
                           difficulty=None, has_diagram: bool | None = None, topics: list[str] | None = None,
                           status: str = "approved", source_type=None, exclude_ids: list[int] | None = None,
                           limit: int = 15, offset: int = 0, source_file_id=None,
                           has_solution: bool | None = None, include_text: bool = False,
                           require_topics: list[str] | None = None, keywords=None, exam_year=None,
                           exam_season=None) -> dict:
    limit = max(1, min(int(limit), 50))
    where, params, used = build_filters(grade=grade, level=level, domain=domain, bagrut_code=bagrut_code,
                                        difficulty=difficulty, has_diagram=has_diagram, status=status,
                                        source_type=source_type, exclude_ids=exclude_ids,
                                        source_file_id=source_file_id, has_solution=has_solution,
                                        require_topics=require_topics, keywords=keywords,
                                        exam_year=exam_year, exam_season=exam_season)
    base = ("FROM exercises e JOIN source_files sf ON sf.id = e.source_file_id"
            " LEFT JOIN exams x ON x.id = e.exam_id WHERE " + " AND ".join(where))
    q = (query_text or "").strip()
    words = _query_words(q)
    topic_terms = [t.strip() for t in (topics or []) if t and t.strip()]
    warnings: list[str] = []
    similarity: dict[int, float] = {}

    with connect() as conn:
        total = conn.execute(f"SELECT count(*) AS n {base}", params).fetchone()["n"]
        rankings: dict[str, list[int]] = {}
        if q:
            try:
                params["qvec"] = "[" + ",".join(f"{x:.7g}" for x in embeddings.embed_one(q)) + "]"
                with conn.transaction():
                    conn.execute("SET LOCAL hnsw.iterative_scan = relaxed_order")
                    conn.execute("SET LOCAL hnsw.ef_search = 200")
                    vec = conn.execute(
                        f"SELECT e.id, 1 - (e.embedding <=> %(qvec)s::vector) AS sim {base}"
                        f" AND e.embedding IS NOT NULL ORDER BY e.embedding <=> %(qvec)s::vector"
                        f" LIMIT {CANDIDATES}", params).fetchall()
                    rankings["vector"] = [r["id"] for r in vec]
                    similarity = {r["id"]: round(float(r["sim"]), 3) for r in vec}
            except Exception as e:  # noqa: BLE001 - lexical ranking still works without vectors
                warnings.append(f"vector ranking skipped: {type(e).__name__}: {e}"[:200])
            # Mean per-word similarity: handles Hebrew prefixes (ב/ה/ו...) and long texts better than the
            # whole query string would.
            params["words"] = words or [q]
            rankings["trigram"] = [r["id"] for r in conn.execute(
                f"SELECT e.id, (SELECT avg(word_similarity(w, coalesce(e.plain_text, '')))"
                f"  FROM unnest(%(words)s::text[]) w) AS s {base}"
                f" ORDER BY s DESC LIMIT {CANDIDATES}", params) if r["s"] >= MIN_TRGM]
            if words:
                params["tsq"] = " | ".join(re.sub(r"[^\w]", "", w) for w in words if re.sub(r"[^\w]", "", w))
                if params["tsq"]:
                    rankings["fts"] = [r["id"] for r in conn.execute(
                        f"SELECT e.id, ts_rank(e.tsv, to_tsquery('simple', %(tsq)s)) AS s {base}"
                        f" AND e.tsv @@ to_tsquery('simple', %(tsq)s) ORDER BY s DESC LIMIT {CANDIDATES}",
                        params)]
        terms = topic_terms + ([q] if q else []) + words
        if terms:
            params["terms"] = terms
            params["like"] = [f"%{t}%" for t in terms]
            rankings["topics"] = [r["id"] for r in conn.execute(
                f"SELECT e.id, (SELECT count(*) FROM unnest(e.topics || e.keywords) t"
                f"  WHERE t = ANY(%(terms)s) OR t ILIKE ANY(%(like)s)"
                f"     OR EXISTS (SELECT 1 FROM unnest(%(terms)s::text[]) w WHERE w ILIKE '%%' || t || '%%')) AS s"
                f" {base} ORDER BY s DESC, e.id LIMIT {CANDIDATES}", params) if r["s"] > 0]
        rankings = {k: v for k, v in rankings.items() if v}

        if q and total and not rankings:
            warnings.append("nothing matched the query text; showing the filtered exercises unranked")
        if rankings:
            fused = _rrf(rankings)
            ordered = sorted(fused, key=lambda i: -fused[i]["score"])
        else:
            # No query: filtered rows, approved/clean first, then by source order.
            ordered = [r["id"] for r in conn.execute(
                f"SELECT e.id {base} ORDER BY e.needs_review, e.source_file_id, e.ordinal NULLS LAST, e.id"
                f" LIMIT 500", params)]
            fused = {i: {"score": None, "matched_by": {}} for i in ordered}

        # Collapse near-duplicates whose canonical also matched.
        present = set(ordered)
        dup_rows = conn.execute("SELECT id, near_duplicate_of FROM exercises WHERE id = ANY(%s)"
                                " AND near_duplicate_of IS NOT NULL", (ordered,)).fetchall() if ordered else []
        hidden = {r["id"]: r["near_duplicate_of"] for r in dup_rows if r["near_duplicate_of"] in present}
        ordered = [i for i in ordered if i not in hidden]
        matched = len(ordered)
        page = ordered[offset:offset + limit]

        rows = {r["id"]: r for r in conn.execute(
            "SELECT e.id, e.hebrew_latex_text, e.grade, e.level, e.bagrut_code, e.domain, e.topics, e.difficulty,"
            " e.diagram_count, e.total_points, e.sub_points, e.status, e.needs_review, e.near_duplicate_of,"
            " e.source_ref, e.source_question_no, coalesce(e.solution_text, e.solution_short) IS NOT NULL AS has_solution,"
            " sf.file_name, e.source_file_id, x.source_type, x.school_year, e.created_at,"
            " e.keywords, e.exam_season, e.exam_year"
            " FROM exercises e JOIN source_files sf ON sf.id = e.source_file_id"
            " LEFT JOIN exams x ON x.id = e.exam_id WHERE e.id = ANY(%s)", (page,))} if page else {}

    results = []
    for i in page:
        r = rows[i]
        sub = [s["label"] for s in (r["sub_points"] or [])]
        results.append({
            "id": i,
            "score": round(fused[i]["score"], 4) if fused[i]["score"] is not None else None,
            "matched_by": fused[i]["matched_by"],
            "similarity": similarity.get(i),
            "grade": r["grade"], "level": r["level"], "bagrut_code": r["bagrut_code"], "domain": r["domain"],
            "domain_he": normalize.DOMAIN_LABELS.get(r["domain"] or ""), "topics": r["topics"],
            "difficulty": r["difficulty"], "diagrams": r["diagram_count"], "sub_questions": len(sub),
            "total_points": r["total_points"], "has_solution": r["has_solution"],
            "status": r["status"], "needs_review": r["needs_review"],
            "source": " · ".join(x for x in (r["source_ref"], r["file_name"]) if x),
            "source_type": r["source_type"], "source_question_no": r["source_question_no"],
            "keywords": r["keywords"], "exam_season": r["exam_season"], "exam_year": r["exam_year"],
            "near_duplicates_hidden": [h for h, c in hidden.items() if c == i],
            "snippet": _snippet(r["hebrew_latex_text"]),
            "source_file_id": r["source_file_id"], "file_name": r["file_name"],
            **({"text": r["hebrew_latex_text"]} if include_text else {}),
        })
    if q and results and not any({"fts", "topics"} & set(x["matched_by"]) for x in results):
        warnings.append("no result contains the query words or matching topic tags; these are only loosely "
                        "similar (see similarity) - the bank may have nothing on this topic")
    if status == "approved" and total == 0:
        warnings.append("no approved exercises match these filters; status='pending_review' searches the "
                        "unreviewed ones (they can only go into a draft exam)")
    return {"filters": used, "query_words": words, "rankings": {k: len(v) for k, v in rankings.items()},
            "total_filtered": total, "matched": matched, "offset": offset, "results": results,
            "warnings": warnings}
