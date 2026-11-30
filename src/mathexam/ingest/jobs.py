"""Ingestion jobs: queued by the MCP tools or the CLI, and executed by the worker process (`python -m mathexam worker`).

The worker is the app container's main process, so jobs keep running when a Claude session ends.
"""

from __future__ import annotations

import logging
import time

from psycopg.types.json import Jsonb

from mathexam.db import connect
from mathexam.ingest import pipeline
from mathexam.ingest.sources import resolve_source

log = logging.getLogger(__name__)

JOB_COLUMNS = "id, source_uri, source_kind, dry_run, status, options, stats, error, created_at, started_at, finished_at"


def enqueue(spec: str, *, dry_run: bool = False, retry_failed: bool = False, extract: bool = True,
            priority: int | None = None) -> dict:
    src = resolve_source(spec)  # validate early, so the caller gets a clear error
    with connect() as conn:
        row = conn.execute(
            f"INSERT INTO ingestion_jobs (source_uri, source_kind, dry_run, options)"
            f" VALUES (%s, %s, %s, %s) RETURNING {JOB_COLUMNS}",
            (spec, src.kind, dry_run,
             Jsonb({"retry_failed": retry_failed, "extract": extract, "priority": priority})),
        ).fetchone()
        conn.commit()
    return row


def get(job_id: int) -> dict | None:
    with connect() as conn:
        return conn.execute(f"SELECT {JOB_COLUMNS} FROM ingestion_jobs WHERE id = %s", (job_id,)).fetchone()


def recent(limit: int = 10) -> list[dict]:
    with connect() as conn:
        return conn.execute(f"SELECT {JOB_COLUMNS} FROM ingestion_jobs ORDER BY id DESC LIMIT %s",
                            (limit,)).fetchall()


def wait(job_id: int, timeout_sec: float, poll: float = 1.0) -> dict:
    deadline = time.monotonic() + timeout_sec
    while True:
        job = get(job_id)
        if job["status"] in ("done", "failed", "cancelled") or time.monotonic() >= deadline:
            return job
        time.sleep(poll)


def _update_stats(job_id: int, stats: dict) -> None:
    with connect() as conn:
        conn.execute("UPDATE ingestion_jobs SET stats = %s WHERE id = %s", (Jsonb(stats), job_id))
        conn.commit()


def _claim() -> dict | None:
    with connect() as conn:
        row = conn.execute(
            f"UPDATE ingestion_jobs SET status = 'running', started_at = now()"
            f" WHERE id = (SELECT id FROM ingestion_jobs WHERE status = 'queued' ORDER BY id"
            f"             FOR UPDATE SKIP LOCKED LIMIT 1)"
            f" RETURNING {JOB_COLUMNS}"
        ).fetchone()
        conn.commit()
    return row


def run_job(job: dict) -> None:
    log.info("job %s: %s (dry_run=%s)", job["id"], job["source_uri"], job["dry_run"])
    options = job["options"] or {}
    try:
        stats = pipeline.run(
            job["source_uri"], dry_run=job["dry_run"], retry_failed=bool(options.get("retry_failed")),
            job_id=job["id"], progress=lambda s: _update_stats(job["id"], s), priority=options.get("priority"),
        )
        file_ids = stats.pop("file_ids", [])
        if not job["dry_run"] and options.get("extract", True) and file_ids:
            from mathexam.extract.run import process_staged

            _update_stats(job["id"], {**stats, "phase": "extracting"})
            ex = process_staged(file_ids=file_ids)  # only this source; the rest waits its turn
            stats["extraction"] = {k: v for k, v in ex.items() if k != "files"} | {
                "files": [{k: f.get(k) for k in ("file_id", "file_name", "route", "exercises", "needs_review",
                                                  "error")} for f in ex["files"]]}
        status, error = "done", None
    except Exception as e:  # noqa: BLE001
        log.exception("job %s failed", job["id"])
        stats, status, error = job.get("stats") or {}, "failed", f"{type(e).__name__}: {e}"
    with connect() as conn:
        conn.execute(
            "UPDATE ingestion_jobs SET status = %s, stats = %s, error = %s, finished_at = now() WHERE id = %s",
            (status, Jsonb(stats), error, job["id"]),
        )
        conn.commit()
    log.info("job %s %s", job["id"], status)


def worker(poll_sec: float = 2.0) -> None:
    logging.basicConfig(level=logging.INFO, format="%(asctime)s %(levelname)s %(name)s: %(message)s")
    logging.getLogger("httpx").setLevel(logging.WARNING)
    logging.getLogger("googleapiclient").setLevel(logging.WARNING)
    with connect() as conn:  # jobs left 'running' by a previous worker process can't finish
        n = conn.execute("UPDATE ingestion_jobs SET status = 'failed', error = 'worker restarted',"
                         " finished_at = now() WHERE status = 'running'").rowcount
        conn.commit()
    if n:
        log.warning("marked %d orphaned running job(s) as failed", n)
    from mathexam.extract.run import release_stale_claims
    if released := release_stale_claims():
        log.warning("returned %d file(s) left 'extracting' to the queue", released)
    log.info("ingestion worker ready")
    last_resume = time.monotonic()  # first automatic resume one interval after start
    while True:
        job = _claim()
        if job:
            run_job(job)
        elif time.monotonic() - last_resume >= AUTO_RESUME_SEC:
            last_resume = time.monotonic()
            _auto_resume()
        else:
            time.sleep(poll_sec)


AUTO_RESUME_SEC = 3600  # when idle, continue the extraction backlog about once an hour


def _auto_resume() -> None:
    """Index exercises that lack a vector, then spend any remaining daily quota on staged files, by priority.
    Stops at the first BudgetExceeded."""
    from mathexam.index import index_exercises
    try:
        idx = index_exercises()
        if idx["embedded"] or idx["retagged"]:
            log.info("indexing: %s retagged, %s embedded, %s near-duplicate(s)", idx["retagged"], idx["embedded"],
                     len(idx["near_duplicates"]))
    except Exception:  # noqa: BLE001 - e.g. Ollama down; try again next hour
        log.exception("indexing failed")
    with connect() as conn:
        staged = conn.execute("SELECT count(*) AS n FROM source_files WHERE status = 'staged'").fetchone()["n"]
    if not staged:
        return
    from mathexam.extract.run import process_staged

    try:
        r = process_staged()
    except Exception:  # noqa: BLE001 - e.g. no API key; try again later
        log.exception("auto-resume failed")
        return
    log.info("auto-resume: extracted %s file(s), %s exercise(s); deferred %s; %s",
             r["files_extracted"], r["exercises"], r["deferred_budget"], r.get("budget", ""))
