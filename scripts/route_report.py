"""Development helper: show the route each staged file would get (no LLM calls).

Run inside the container:  python scripts/route_report.py
"""

from pathlib import Path

from mathexam.config import get_settings
from mathexam.db import connect
from mathexam.extract import docx_native
from mathexam.extract.run import choose_route

with connect() as conn:
    files = conn.execute("SELECT id, sha256, file_name, file_ext, staged_path FROM source_files"
                         " WHERE status IN ('staged', 'extracted') ORDER BY id").fetchall()
for f in files:
    doc = None
    if f["staged_path"].endswith(".docx"):
        doc = docx_native.load(Path(f["staged_path"]), get_settings().data_dir / "work" / f["sha256"][:16])
    route = choose_route(f, doc, "auto")
    extra = ""
    if doc:
        n_chunks = len(docx_native.chunks(doc))
        extra = (f"garble={doc.garble_score} {doc.garble_detail} images={len(doc.images)} "
                 f"metafiles={doc.metafiles} chars={len(doc.markdown)} chunks={n_chunks}")
    print(f"[{f['id']}] {route:6} {f['file_name'][:45]:45} {extra}")
