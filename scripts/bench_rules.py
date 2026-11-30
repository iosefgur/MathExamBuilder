"""Benchmark the rule-based splitter against the golden anchors and the Gemini result (no LLM calls).

Run inside the container:  python scripts/bench_rules.py FILE_ID [--show N]
"""

import json
import sys
from pathlib import Path

from mathexam.config import get_settings
from mathexam.db import connect
from mathexam.eval import _norm
from mathexam.extract import docx_native, latex
from mathexam.extract.rules_split import split

fid = int(sys.argv[1])
show = int(sys.argv[sys.argv.index("--show") + 1]) if "--show" in sys.argv else 0
with connect() as c:
    f = c.execute("SELECT sha256, file_name, staged_path FROM source_files WHERE id = %s", (fid,)).fetchone()
    gemini_n = c.execute("SELECT count(*) AS n FROM exercises WHERE source_file_id = %s", (fid,)).fetchone()["n"]
doc = docx_native.load(Path(f["staged_path"]), get_settings().data_dir / "work" / f["sha256"][:16])
exs, stats = split(doc.markdown)
golden = json.loads(Path("tests/golden/expected.json").read_text(encoding="utf-8")).get(f["file_name"], {})
anchors = [_norm(a) for a in golden.get("anchors", [])]
found = sum(any(a in _norm(f"{e.source_ref or ''} | {e.text}") for e in exs) for a in anchors)
merged = sum(sum(a in _norm(f"{e.source_ref or ''} | {e.text}") for a in anchors) > 1 for e in exs)
latex_ok = sum(latex.validate(e.text)["ok"] for e in exs)
print(json.dumps({"file": f["file_name"], "rules": stats, "gemini_exercises": gemini_n,
                  "anchors_found": f"{found}/{len(anchors)}", "exercises_with_2+_anchors": merged,
                  "latex_valid": f"{latex_ok}/{len(exs)}"}, ensure_ascii=False, indent=1))
for e in exs[:show]:
    print(f"--- q{e.number} | {e.source_ref} | section={e.section} | subs={e.sub_count} | imgs={e.image_ids}")
    print(e.text[:400])
    if e.solution:
        print("   [solution]", " / ".join(e.solution)[:200])
