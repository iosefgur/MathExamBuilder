"""File registry: source_files (one row per unique content) and source_file_locations."""

from __future__ import annotations

import hashlib
import zipfile
from pathlib import Path

from psycopg.types.json import Jsonb

from mathexam.ingest.models import DiscoveredFile


def sha256_file(path: Path, chunk: int = 1 << 20) -> str:
    h = hashlib.sha256()
    with open(path, "rb") as f:
        while block := f.read(chunk):
            h.update(block)
    return h.hexdigest()


def docx_fingerprint(path: Path) -> str | None:
    """sha256 of word/document.xml, or None if the file isn't a readable .docx."""
    try:
        with zipfile.ZipFile(path) as z:
            return hashlib.sha256(z.read("word/document.xml")).hexdigest()
    except (zipfile.BadZipFile, KeyError, OSError):
        return None


def file_by_fingerprint(conn, fp: str) -> dict | None:
    return conn.execute("SELECT id, status FROM source_files WHERE content_fp = %s LIMIT 1", (fp,)).fetchone()


def find_location(conn, df: DiscoveredFile) -> dict | None:
    key, val = ("external_id", df.external_id) if df.external_id else ("source_uri", df.source_uri)
    return conn.execute(
        f"SELECT l.id AS location_id, l.mtime, l.external_version, f.id AS file_id, f.sha256,"
        f"       f.status, f.size_bytes, f.staged_path"
        f"  FROM source_file_locations l JOIN source_files f ON f.id = l.source_file_id"
        f" WHERE l.{key} = %s",
        (val,),
    ).fetchone()


def unchanged(loc: dict, df: DiscoveredFile) -> bool:
    if df.external_id:
        return loc["external_version"] == df.external_version
    return loc["mtime"] == df.mtime and loc["size_bytes"] == df.size


def file_by_sha(conn, sha: str) -> dict | None:
    return conn.execute("SELECT id, status FROM source_files WHERE sha256 = %s", (sha,)).fetchone()


def file_by_md5(conn, md5: str) -> dict | None:
    return conn.execute("SELECT id, status FROM source_files WHERE drive_md5 = %s LIMIT 1", (md5,)).fetchone()


def insert_file(conn, df: DiscoveredFile, sha: str, hints: dict, job_id: int | None,
                content_fp: str | None = None) -> int:
    row = conn.execute(
        "INSERT INTO source_files (sha256, drive_md5, file_name, file_ext, size_bytes, hints, job_id, content_fp)"
        " VALUES (%s, %s, %s, %s, %s, %s, %s, %s)"
        " ON CONFLICT (sha256) DO NOTHING RETURNING id",
        (sha, df.drive_md5, df.name, df.ext, df.size, Jsonb(hints), job_id, content_fp),
    ).fetchone()
    return row["id"] if row else file_by_sha(conn, sha)["id"]


def upsert_location(conn, file_id: int, df: DiscoveredFile) -> None:
    conn.execute(
        "INSERT INTO source_file_locations"
        "   (source_file_id, source_kind, source_uri, rel_path, mtime, external_id, external_version)"
        " VALUES (%s, %s, %s, %s, %s, %s, %s)"
        " ON CONFLICT (source_uri) DO UPDATE SET source_file_id = EXCLUDED.source_file_id,"
        "   rel_path = EXCLUDED.rel_path, mtime = EXCLUDED.mtime,"
        "   external_id = EXCLUDED.external_id, external_version = EXCLUDED.external_version,"
        "   last_seen_at = now()",
        (file_id, df.source_kind, df.source_uri, df.rel_path, df.mtime, df.external_id, df.external_version),
    )


def touch_location(conn, location_id: int) -> None:
    conn.execute("UPDATE source_file_locations SET last_seen_at = now() WHERE id = %s", (location_id,))


def set_staged(conn, file_id: int, staged_path: str) -> None:
    conn.execute("UPDATE source_files SET status = 'staged', staged_path = %s, error = NULL WHERE id = %s",
                 (staged_path, file_id))


def set_failed(conn, file_id: int, error: str) -> None:
    conn.execute("UPDATE source_files SET status = 'failed', error = %s, attempts = attempts + 1 WHERE id = %s",
                 (error[:2000], file_id))
