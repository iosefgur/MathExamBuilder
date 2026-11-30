"""Estimate LLM requests for a folder (PDF pages / 3, Word ~1 per 10K chars). No LLM calls, nothing stored.

Run inside the container:  python scripts/estimate_requests.py /mnt/library/nas [--top 15]
"""

import subprocess
import sys
from pathlib import Path

import pymupdf

from mathexam.ingest.models import DiscoveredFile
from mathexam.ingest.rules import skip_reason, word_stems

root = Path(sys.argv[1])
top = int(sys.argv[sys.argv.index("--top") + 1]) if "--top" in sys.argv else 15
rows = []
for d in sorted({p.parent for p in root.rglob("*") if p.is_file()}):
    names = [p.name for p in d.iterdir() if p.is_file()]
    stems = word_stems(names)
    for p in sorted(d.iterdir()):
        if not p.is_file():
            continue
        df = DiscoveredFile("nas", "", p.relative_to(root).as_posix(), p.name, p.suffix.lower(),
                            sibling_word_stems=stems)
        if skip_reason(df):
            continue
        if df.ext == ".pdf":
            try:
                with pymupdf.open(str(p)) as doc:
                    pages = doc.page_count
            except Exception:  # noqa: BLE001
                pages = 0
            req = -(-pages // 3)
        elif df.ext in (".docx",):
            txt = subprocess.run(["pandoc", str(p), "-t", "plain"], capture_output=True, text=True).stdout
            pages, req = None, max(1, -(-len(txt) // 10000))
        else:
            pages, req = None, 2
        rows.append((req, pages, df.rel_path))
rows.sort(key=lambda r: r[0], reverse=True)
total = sum(r[0] for r in rows)
print(f"files: {len(rows)}  estimated requests: {total}  (~{-(-total // 20)} days at 20/day, "
      f"~{-(-total // 40)} days with two models)")
big = [r for r in rows if r[0] >= 10]
print(f"files needing 10+ requests: {len(big)} -> {sum(r[0] for r in big)} requests")
for req, pages, rel in rows[:top]:
    print(f"{req:4d} req  {pages if pages is not None else '-':>4} pp  {rel}")
