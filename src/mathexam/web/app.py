"""Phase 8: web app over the exercise bank (search, exercise view, exam basket, Word export).

Starlette (already installed with the MCP SDK) + a static RTL front end in ./static (KaTeX from a CDN).
Run: python -m mathexam.web  (compose service `web`, http://localhost:8080).
"""

from __future__ import annotations

from pathlib import Path

from starlette.applications import Starlette
from starlette.concurrency import run_in_threadpool
from starlette.exceptions import HTTPException
from starlette.requests import Request
from starlette.responses import FileResponse, JSONResponse
from starlette.routing import Mount, Route
from starlette.staticfiles import StaticFiles

from mathexam.config import get_settings
from mathexam.db import connect
from mathexam.extract import normalize

STATIC = Path(__file__).parent / "static"
STATUS_LABELS = {"approved": "מאושר", "pending_review": "ממתין לבדיקה", "needs_reextract": "לחילוץ מחדש",
                 "duplicate": "כפול", "rejected": "נדחה"}
LEVEL_LABELS = {"MS_A": "הקבצה א'", "MS_B": "הקבצה ב'", "MS_C": "הקבצה ג'", "MS_ATUDA": "עתודה",
                "U3": '3 יח"ל', "U4": '4 יח"ל', "U5": '5 יח"ל'}
SOURCE_TYPE_LABELS = {"EXAM": "מבחן", "MOCK": "מתכונת", "BAGRUT": "בגרות", "WORKSHEET": "דף עבודה",
                      "COLLECTION": "אוסף שאלות", "TEACHING": "משאבי הוראה"}


def _bool(v: str | None) -> bool | None:
    if v in (None, "", "any"):
        return None
    return v.lower() in ("1", "true", "yes", "on")


def _ints(values: list[str]) -> list[int]:
    out = []
    for v in values:
        for part in v.split(","):
            if part.strip():
                try:
                    out.append(int(part))
                except ValueError as e:
                    raise HTTPException(400, f"not a number: {part!r}") from e
    return out


def _strs(values: list[str]) -> list[str]:
    return [p.strip() for v in values for p in v.split(",") if p.strip()]


# ------------------------------------------------------------------ data access (sync, run in a thread)
def _meta() -> dict:
    with connect() as conn:
        live = "status NOT IN ('duplicate', 'rejected')"
        count = lambda col: {r["k"]: r["n"] for r in conn.execute(
            f"SELECT {col} AS k, count(*) AS n FROM exercises WHERE {live} GROUP BY 1")}
        domains, grades, levels = count("domain"), count("grade"), count("level")
        diffs = count("difficulty")
        statuses = {r["k"]: r["n"] for r in conn.execute(
            "SELECT status AS k, count(*) AS n FROM exercises GROUP BY 1")}
        topics = conn.execute(
            f"SELECT t AS topic, count(*) AS n FROM exercises, unnest(topics) t WHERE {live}"
            " GROUP BY 1 ORDER BY 2 DESC, 1 LIMIT 40").fetchall()
        sources = conn.execute(
            "SELECT f.id, f.file_name, count(e.id) AS n, min(e.source_ref) AS sample_ref FROM source_files f"
            " JOIN exercises e ON e.source_file_id = f.id GROUP BY f.id ORDER BY f.file_name").fetchall()
        exports = conn.execute("SELECT count(*) AS n FROM exports").fetchone()["n"]
        keywords = conn.execute(
            f"SELECT k AS keyword, count(*) AS n FROM exercises, unnest(keywords) k WHERE {live}"
            " GROUP BY 1 ORDER BY 2 DESC, 1 LIMIT 60").fetchall()
        years = conn.execute(
            f"SELECT exam_year AS code, count(*) AS n FROM exercises WHERE {live} AND exam_year IS NOT NULL"
            " GROUP BY 1 ORDER BY 1 DESC").fetchall()
    return {
        "total": sum(v for k, v in statuses.items() if k not in ("duplicate", "rejected")),
        "statuses": [{"code": k, "label": STATUS_LABELS.get(k, k), "count": v} for k, v in statuses.items()],
        "domains": [{"code": k, "label": normalize.DOMAIN_LABELS.get(k, k), "count": domains.get(k, 0)}
                    for k in normalize.DOMAIN_LABELS if domains.get(k)],
        "grades": [{"code": g, "count": n} for g, n in sorted((g, n) for g, n in grades.items() if g)],
        "levels": [{"code": k, "label": LEVEL_LABELS.get(k, k), "count": levels.get(k, 0)}
                   for k in LEVEL_LABELS if levels.get(k)],
        "difficulties": [{"code": d, "count": diffs.get(d, 0)} for d in (1, 2, 3)],
        "topics": topics, "sources": sources, "exports": exports, "keywords": keywords,
        "years": [{"code": r["code"], "count": r["n"]} for r in years],
        "source_types": SOURCE_TYPE_LABELS, "status_labels": STATUS_LABELS, "level_labels": LEVEL_LABELS,
    }


def _search(qp) -> dict:
    from mathexam.search import SearchError, hybrid_exercise_search
    try:
        return hybrid_exercise_search(
            query_text=qp.get("q", ""),
            grade=qp.get("grade") or None,
            level=_strs(qp.getlist("level")) or None,
            domain=_strs(qp.getlist("domain")) or None,
            difficulty=_ints(qp.getlist("difficulty")) or None,
            has_diagram=_bool(qp.get("has_diagram")),
            has_solution=_bool(qp.get("has_solution")),
            topics=_strs(qp.getlist("topic")) or None,
            require_topics=_strs(qp.getlist("topic")) or None,
            status=qp.get("status") or "any",
            source_file_id=_ints(qp.getlist("source")) or None,
            keywords=_strs(qp.getlist("keyword")) or None,
            exam_year=_ints(qp.getlist("year")) or None,
            exam_season=_strs(qp.getlist("season")) or None,
            limit=int(qp.get("limit", 24)), offset=int(qp.get("offset", 0)),
            include_text=True,
        )
    except SearchError as e:
        raise HTTPException(400, str(e)) from e


def _exercise(exercise_id: int) -> dict:
    from mathexam.review import ReviewError, get_exercise
    try:
        ex = get_exercise(exercise_id)
    except ReviewError as e:
        raise HTTPException(404, str(e)) from e
    for d in ex["diagrams"]:
        d.pop("path", None)
        d["url"] = f"/api/diagram/{exercise_id}/{d['ordinal']}"
    ex["domain_he"] = normalize.DOMAIN_LABELS.get(ex.get("domain") or "")
    ex["status_he"] = STATUS_LABELS.get(ex["status"], ex["status"])
    ex.pop("locations", None)
    return ex


def _diagram_path(exercise_id: int, ordinal: int) -> Path:
    with connect() as conn:
        row = conn.execute("SELECT file_path FROM diagrams WHERE exercise_id = %s AND ordinal = %s"
                           " ORDER BY id LIMIT 1", (exercise_id, ordinal)).fetchone()
    if row is None:
        raise HTTPException(404, "no such diagram")
    return _inside(Path(row["file_path"]), get_settings().data_dir)


def _inside(path: Path, root: Path) -> Path:
    p = path.resolve()
    try:
        p.relative_to(root.resolve())
    except ValueError as e:
        raise HTTPException(403, "outside the data folder") from e
    if not p.is_file():
        raise HTTPException(404, "file not found")
    return p


def _export_url(container_path: str) -> str:
    rel = Path(container_path).resolve().relative_to((get_settings().data_dir / "exports").resolve())
    return "/api/exports/" + rel.as_posix()


def _compile(body: dict) -> dict:
    from mathexam.exam_compiler import CompileError, compile_exam
    ids = body.get("exercise_ids") or []
    try:
        r = compile_exam([int(i) for i in ids], body.get("header_info") or {}, body.get("output_path"),
                         body.get("options") or {})
    except CompileError as e:
        raise HTTPException(400, str(e)) from e
    for f in r["files"]:
        f["url"] = _export_url(f["path"])
    if r.get("preview_pages"):
        stem = Path(r["output_path"]).stem
        r["preview_urls"] = [f"/api/exports/preview/{stem}/page{i + 1}.png" for i in range(len(r["preview_pages"]))]
    return r


# ------------------------------------------------------------------ routes
async def index(_: Request):
    return FileResponse(STATIC / "index.html", headers={"Cache-Control": "no-cache"})


async def meta(_: Request):
    return JSONResponse(_jsonable(await run_in_threadpool(_meta)))


async def search(request: Request):
    return JSONResponse(_jsonable(await run_in_threadpool(_search, request.query_params)))


async def exercise(request: Request):
    return JSONResponse(_jsonable(await run_in_threadpool(_exercise, int(request.path_params["id"]))))


def _jsonable(obj):
    if isinstance(obj, dict):
        return {k: _jsonable(v) for k, v in obj.items()}
    if isinstance(obj, (list, tuple)):
        return [_jsonable(v) for v in obj]
    if isinstance(obj, (str, int, float, bool)) or obj is None:
        return obj
    return str(obj)  # datetimes, decimals


async def diagram(request: Request):
    p = await run_in_threadpool(_diagram_path, int(request.path_params["id"]), int(request.path_params["ordinal"]))
    return FileResponse(p, headers={"Cache-Control": "max-age=3600"})


async def export_file(request: Request):
    root = get_settings().data_dir / "exports"
    p = _inside(root / request.path_params["path"], root)
    if p.suffix == ".docx":
        return FileResponse(p, filename=p.name, media_type="application/vnd.openxmlformats-officedocument."
                                                            "wordprocessingml.document")
    return FileResponse(p)


async def compile_(request: Request):
    try:
        body = await request.json()
    except ValueError as e:
        raise HTTPException(400, "body must be JSON") from e
    return JSONResponse(_jsonable(await run_in_threadpool(_compile, body)))


async def http_error(_: Request, exc: HTTPException):
    return JSONResponse({"error": exc.detail}, status_code=exc.status_code)


app = Starlette(
    routes=[
        Route("/", index),
        Route("/api/meta", meta),
        Route("/api/search", search),
        Route("/api/exercise/{id:int}", exercise),
        Route("/api/diagram/{id:int}/{ordinal:int}", diagram),
        Route("/api/exports/{path:path}", export_file),
        Route("/api/compile", compile_, methods=["POST"]),
        Mount("/static", StaticFiles(directory=STATIC), name="static"),
    ],
    exception_handlers={HTTPException: http_error},
)
