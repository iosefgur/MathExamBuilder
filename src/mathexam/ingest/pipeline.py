"""Ingestion pipeline (phase 1): discover → skip rules → dedupe → register → stage.

Outcome per file (counted in stats):
  known             same location, unchanged since the last run (nothing to do)
  new               new content: registered, then staged (or 'would be' in a dry run)
  duplicate_content same content as a file already registered (only a location is added)
  skipped_<reason>  filtered by rules.skip_reason (not registered)
  retried           a failed file was staged again (retry_failed=True)
  failed            an error while processing; for registered files, the error is stored on source_files
Phase 2 will pick up files with status 'staged'.
"""

from __future__ import annotations

import logging
import time
from collections import Counter, defaultdict
from pathlib import Path
from typing import Callable

from mathexam.config import get_settings
from mathexam.db import connect
from mathexam.ingest import registry
from mathexam.ingest.convert import NEEDS_DOCX, to_docx
from mathexam.ingest.hints import parse_hints
from mathexam.ingest.models import DiscoveredFile
from mathexam.ingest.priority import COLLECTION_PRIORITY, default_priority
from mathexam.ingest.rules import skip_reason
from mathexam.ingest.sources import Source, resolve_source

log = logging.getLogger(__name__)
SAMPLES_PER_KEY = 15


class Stats:
    def __init__(self, source: Source, dry_run: bool):
        self.counts: Counter = Counter()
        self.samples: dict[str, list[str]] = defaultdict(list)
        self.meta = {"source": source.uri, "source_kind": source.kind, "dry_run": dry_run}
        self.t0 = time.monotonic()
        self.file_ids: set[int] = set()  # registered files seen in this run (not skipped)

    def add(self, key: str, sample: str | None = None) -> None:
        self.counts[key] += 1
        if sample and len(self.samples[key]) < SAMPLES_PER_KEY:
            self.samples[key].append(sample)

    def as_dict(self) -> dict:
        return {**self.meta, "elapsed_sec": round(time.monotonic() - self.t0, 1),
                "counts": dict(sorted(self.counts.items())), "samples": dict(self.samples)}


def run(spec: str, *, dry_run: bool = False, retry_failed: bool = False, job_id: int | None = None,
        progress: Callable[[dict], None] | None = None, progress_every: int = 25,
        priority: int | None = None) -> dict:
    """Returns the stats dict; key "file_ids" lists the registered files seen (for scoped extraction).
    With `priority`, those files get that extraction priority (lower = sooner)."""
    source = resolve_source(spec)
    stats = Stats(source, dry_run)
    staging = get_settings().data_dir / "staging"
    seen: set[str] = set()  # content hashes seen in this run (catches duplicates inside a dry run)
    with connect() as conn:
        for df in source.iter_files():
            stats.add("scanned")
            reason = skip_reason(df)
            if reason:
                stats.add(f"skipped_{reason}", df.rel_path)
            else:
                try:
                    outcome = _process(conn, source, df, staging, dry_run, retry_failed, job_id, seen)
                    conn.commit()
                    stats.add(outcome, df.rel_path if outcome != "known" else None)
                    if not dry_run and (loc := registry.find_location(conn, df)):
                        stats.file_ids.add(loc["file_id"])
                except Exception as e:  # noqa: BLE001 - one bad file must not stop the job
                    conn.rollback()
                    log.exception("failed: %s", df.rel_path)
                    stats.add("failed", f"{df.rel_path}: {type(e).__name__}: {e}"[:300])
            if progress and stats.counts["scanned"] % progress_every == 0:
                progress(stats.as_dict())
        if not dry_run and stats.file_ids:
            ids = sorted(stats.file_ids)
            if priority is not None:  # large collections stay last
                conn.execute("UPDATE source_files SET priority = %s WHERE id = ANY(%s) AND priority < %s",
                             (priority, ids, COLLECTION_PRIORITY))
                conn.commit()
        if not dry_run:
            from mathexam.extract.solutions import link_solution_files
            stats.meta["solution_files"] = link_solution_files(conn)
    return {**stats.as_dict(), "file_ids": sorted(stats.file_ids)}


def _process(conn, source: Source, df: DiscoveredFile, staging: Path,
             dry_run: bool, retry_failed: bool, job_id: int | None, seen: set[str]) -> str:
    loc = registry.find_location(conn, df)
    if loc and registry.unchanged(loc, df):
        if retry_failed and loc["status"] == "failed":
            if dry_run:
                return "would_retry"
            _stage(conn, source, df, loc["file_id"], loc["sha256"], staging, path=None)
            return "retried"
        registry.touch_location(conn, loc["location_id"])
        return "known"

    # Drive binaries carry an md5 checksum, so a duplicate can be caught without downloading.
    if df.drive_md5 and (existing := registry.file_by_md5(conn, df.drive_md5)):
        if not dry_run:
            registry.upsert_location(conn, existing["id"], df)
        return "duplicate_content"

    if dry_run:
        if df.local_path is not None:  # hashing local/NAS files is cheap enough for a dry run
            sha = registry.sha256_file(df.local_path)
            fp = registry.docx_fingerprint(df.local_path) if df.ext == ".docx" else None
            if sha in seen or (fp and fp in seen) or registry.file_by_sha(conn, sha) \
                    or (fp and registry.file_by_fingerprint(conn, fp)):
                return "duplicate_content"
            seen.update(x for x in (sha, fp) if x)
        elif df.drive_md5:
            if df.drive_md5 in seen:
                return "duplicate_content"
            seen.add(df.drive_md5)
        return "new"  # for Drive Google Docs, content duplicates only show up after export

    path = source.fetch(df, staging)
    sha = registry.sha256_file(path)
    fp = registry.docx_fingerprint(path) if df.ext == ".docx" else None
    existing = registry.file_by_sha(conn, sha) or (fp and registry.file_by_fingerprint(conn, fp))
    if existing:
        registry.upsert_location(conn, existing["id"], df)
        if df.local_path is None:
            path.unlink(missing_ok=True)  # discard the redundant download
        return "duplicate_content"

    file_id = registry.insert_file(conn, df, sha, parse_hints(df.rel_path), job_id, content_fp=fp)
    registry.upsert_location(conn, file_id, df)
    if (prio := default_priority(df.rel_path)) is not None:
        conn.execute("UPDATE source_files SET priority = %s WHERE id = %s", (prio, file_id))
    conn.commit()  # the file is registered even if staging fails below
    _stage(conn, source, df, file_id, sha, staging, path=path)
    return "new"


def _stage(conn, source: Source, df: DiscoveredFile, file_id: int, sha: str, staging: Path,
           path: Path | None) -> None:
    """Make a .docx/.pdf/image ready for extraction and record its path. Errors mark the file failed."""
    try:
        if path is None or not path.exists():
            path = source.fetch(df, staging)
        if df.ext in NEEDS_DOCX:
            path = to_docx(path, staging / "converted" / f"{sha}.docx")
        registry.set_staged(conn, file_id, str(path))
    except Exception as e:  # noqa: BLE001
        conn.rollback()
        registry.set_failed(conn, file_id, f"staging: {type(e).__name__}: {e}")
        conn.commit()
        raise
