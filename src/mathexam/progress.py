"""A one-screen progress report: queue, exercises, today's quota, recent files.

CLI:  python -m mathexam progress
"""

from __future__ import annotations

from mathexam.db import connect
from mathexam.llm.base import quota_day

QUOTA_PER_MODEL = 20  # observed free-tier daily requests per Gemini model


def report() -> str:
    day = quota_day("gemini")
    with connect() as c:
        by_status = {r["status"]: r["n"] for r in c.execute(
            "SELECT status, count(*) AS n FROM source_files GROUP BY status")}
        queue = c.execute(
            "SELECT priority, count(*) AS files,"
            "       sum(CASE WHEN file_ext = '.pdf' THEN 1 ELSE 0 END) AS pdfs"
            "  FROM source_files WHERE status IN ('staged', 'extracting') GROUP BY priority ORDER BY priority"
        ).fetchall()
        ex = c.execute(
            "SELECT count(*) AS total,"
            "       count(*) FILTER (WHERE status = 'pending_review') AS pending,"
            "       count(*) FILTER (WHERE status = 'approved') AS approved,"
            "       count(*) FILTER (WHERE needs_review) AS flagged,"
            "       count(*) FILTER (WHERE diagram_count > 0) AS with_diagrams FROM exercises").fetchone()
        usage = c.execute("SELECT model, requests FROM llm_usage WHERE day = %s AND provider = 'gemini'"
                          " ORDER BY model", (day,)).fetchall()
        recent = c.execute(
            "SELECT f.id, f.file_name, f.updated_at, (SELECT count(*) FROM exercises e"
            "  WHERE e.source_file_id = f.id) AS n FROM source_files f WHERE f.status = 'extracted'"
            " ORDER BY f.updated_at DESC LIMIT 8").fetchall()
        failed = c.execute("SELECT id, file_name, left(error, 90) AS error FROM source_files"
                           " WHERE status = 'failed' ORDER BY id LIMIT 5").fetchall()

    est = sum(2 * (q["files"] - q["pdfs"]) + 4 * q["pdfs"] for q in queue)
    used = sum(u["requests"] for u in usage)
    lines = [
        "=== Extraction progress ===",
        "Files:     " + "  ".join(f"{k}={v}" for k, v in sorted(by_status.items())),
        "Queue:     " + ("  ".join(f"priority {q['priority']}: {q['files']} files" for q in queue) or "empty"),
        f"Remaining: ~{est} requests  (~{-(-est // 40)}-{-(-est // 20)} days at 20-40 requests/day)",
        f"Exercises: {ex['total']} total  |  pending review {ex['pending']}  |  approved {ex['approved']}"
        f"  |  flagged {ex['flagged']}  |  with diagrams {ex['with_diagrams']}",
        f"Today ({day}, Pacific): {used} Gemini requests  "
        + "  ".join(f"{u['model']}={u['requests']}/{QUOTA_PER_MODEL}" for u in usage),
        "Recently extracted:",
        *[f"  [{r['id']}] {r['updated_at']:%m-%d %H:%M}  {r['n']:3d} ex  {r['file_name'][:60]}" for r in recent],
    ]
    if failed:
        lines += ["Failed:", *[f"  [{r['id']}] {r['file_name'][:45]}: {r['error']}" for r in failed]]
    return "\n".join(lines)
