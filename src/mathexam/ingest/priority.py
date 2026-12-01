"""Extraction priority by path pattern and size (lower = sooner)."""

from __future__ import annotations

import re
from pathlib import Path, PurePosixPath

from mathexam.db import connect

# Multi-exam compilations ("חוברת בגרויות 371", "אוסף שאלות בגרות 372", "בגרויות 371 עד תשפו חורף",
# "בגרויות 172 2022-2024") are extracted last (user decision 2026-12-01): single exams come first, and the
# compilations' repeats of them are then caught as near-duplicates.
COLLECTION_PRIORITY = 900
_COLLECTION = re.compile(r"חוברת(?!\s*עבודה)|אוסף|בגרויות.*(?:(?<![א-ת])עד(?![א-ת])|\d{4}\s*-\s*\d{4})")


def default_priority(rel_path: str) -> int | None:
    """The priority a new file gets from its name, or None for the default."""
    return COLLECTION_PRIORITY if _COLLECTION.search(PurePosixPath(rel_path).stem) else None


def _pdf_pages(path: str) -> int:
    import pymupdf
    try:
        with pymupdf.open(path) as doc:
            return doc.page_count
    except Exception:  # noqa: BLE001
        return 0


def set_priority(path_pattern: str, priority: int, min_pages: int | None = None) -> dict:
    with connect() as conn:
        rows = conn.execute(
            "SELECT DISTINCT f.id, f.file_ext, f.staged_path, f.status, l.rel_path"
            "  FROM source_files f JOIN source_file_locations l ON l.source_file_id = f.id"
            " WHERE l.rel_path ~* %s AND f.status IN ('new', 'staged', 'failed')", (path_pattern,)).fetchall()
        chosen = []
        for r in rows:
            if min_pages is not None:
                if r["file_ext"] != ".pdf" or not r["staged_path"] or not Path(r["staged_path"]).exists():
                    continue
                if _pdf_pages(r["staged_path"]) < min_pages:
                    continue
            chosen.append(r)
        ids = sorted({r["id"] for r in chosen})
        if ids:
            conn.execute("UPDATE source_files SET priority = %s WHERE id = ANY(%s)", (priority, ids))
            conn.commit()
    return {"updated": len(ids), "priority": priority, "examples": [r["rel_path"] for r in chosen[:10]]}
