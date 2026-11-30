"""Development helper: convert staged .docx files with Pandoc and summarize their structure.

Run inside the container:  python scripts/inspect_staged.py [--dump FILE_ID]
"""

import argparse
import re
import subprocess
import tempfile
from collections import Counter
from pathlib import Path

from mathexam.db import connect

PANDOC_TO = "markdown-raw_html-native_divs-native_spans-fenced_divs-bracketed_spans-header_attributes-link_attributes+tex_math_dollars"


def to_md(path: str, media: Path) -> str:
    r = subprocess.run(["pandoc", path, "-f", "docx", "-t", PANDOC_TO, "--wrap=none",
                        f"--extract-media={media}"], capture_output=True, text=True, check=True)
    return r.stdout


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--dump", type=int)
    ap.add_argument("--chars", type=int, default=6000)
    args = ap.parse_args()
    with connect() as c:
        rows = c.execute("SELECT id, file_name, file_ext, staged_path FROM source_files"
                         " WHERE status = 'staged' ORDER BY id").fetchall()
    for r in rows:
        if r["file_ext"] != ".docx" or (args.dump and r["id"] != args.dump):
            continue
        with tempfile.TemporaryDirectory() as tmp:
            md = to_md(r["staged_path"], Path(tmp))
            media = Counter(p.suffix.lower() for p in Path(tmp).rglob("*") if p.is_file())
        if args.dump:
            print(md[: args.chars])
            return
        q_headers = re.findall(r"^\W*שאלה\s*(?:מספר\s*)?(\d+)", md, flags=re.M)
        print(f"[{r['id']}] {r['file_name'][:55]}")
        print(f"    chars={len(md)}  inline_math={len(re.findall(r'(?<![$])[$][^$]+[$](?![$])', md))}"
              f"  display_math={md.count('$$') // 2}  images={sum(media.values())} {dict(media)}")
        print(f"    'שאלה N' headers: {len(q_headers)} -> {q_headers[:25]}")


if __name__ == "__main__":
    main()
