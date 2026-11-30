"""System health report shared by the CLI and the MCP `health` tool."""

from __future__ import annotations

import shutil

from mathexam import embeddings
from mathexam.config import get_settings
from mathexam.db import connect


def health() -> dict:
    s = get_settings()
    report: dict = {}

    try:
        with connect() as conn:
            exts = {r["extname"] for r in conn.execute("SELECT extname FROM pg_extension")}
            mig = [r["version"] for r in conn.execute(
                "SELECT version FROM schema_migrations ORDER BY version")]
            counts = conn.execute(
                "SELECT (SELECT count(*) FROM source_files) AS files,"
                "       (SELECT count(*) FROM exercises) AS exercises,"
                "       (SELECT count(*) FROM exercises WHERE status = 'approved') AS approved"
            ).fetchone()
        report["db"] = {"ok": True, "extensions": sorted(exts & {"vector", "pg_trgm"}),
                        "migrations": mig, **counts}
    except Exception as e:  # noqa: BLE001 - this is a report, not control flow
        report["db"] = {"ok": False, "error": f"{type(e).__name__}: {e}"}

    report["embeddings"] = {"model": s.embed_model, "available": embeddings.model_available()}

    nas_root = s.nas_library_root
    try:
        top = sorted(p.name for p in nas_root.iterdir() if p.is_dir())
        report["nas"] = {"ok": True, "root": str(nas_root), "top_folders": len(top), "sample": top[:8]}
    except OSError as e:
        report["nas"] = {"ok": False, "root": str(nas_root), "error": f"{type(e).__name__}: {e.strerror or e}"}

    report["local_library"] = {"ok": s.local_library.is_dir(),
                               "files": sum(1 for p in s.local_library.rglob("*") if p.is_file())
                               if s.local_library.is_dir() else 0}
    report["tools"] = {name: bool(shutil.which(name)) for name in ("pandoc", "soffice")}
    report["assets"] = {"mml2omml_xsl": s.mml2omml_xsl.is_file()}
    report["secrets"] = {  # presence only, never contents
        "gdrive_credentials": s.gdrive_credentials is not None,
        "gemini_api_key": bool(s.gemini_api_key),
    }
    return report
