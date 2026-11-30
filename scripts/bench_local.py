"""Benchmark a local Ollama model on the start of a Word file: speed, boundaries (golden anchors), LaTeX.

Run inside the container:  python scripts/bench_local.py FILE_ID [--chars 3000] [--model qwen3:8b]
Nothing is stored in the database.
"""

import argparse
import json
from pathlib import Path

from mathexam.config import get_settings
from mathexam.db import connect
from mathexam.eval import _norm
from mathexam.extract import docx_native, latex, prompts
from mathexam.extract.fixups import fix_result
from mathexam.extract.schema import ExtractionResult
from mathexam.llm import TextPart
from mathexam.llm.ollama import OllamaProvider

ap = argparse.ArgumentParser()
ap.add_argument("file_id", type=int)
ap.add_argument("--chars", type=int, default=3000)
ap.add_argument("--model", default="qwen3:8b")
args = ap.parse_args()

with connect() as c:
    f = c.execute("SELECT f.sha256, f.file_name, f.staged_path, f.hints, (SELECT rel_path FROM"
                  " source_file_locations l WHERE l.source_file_id = f.id LIMIT 1) AS rel_path"
                  " FROM source_files f WHERE f.id = %s", (args.file_id,)).fetchone()
doc = docx_native.load(Path(f["staged_path"]), get_settings().data_dir / "work" / f["sha256"][:16])
text = docx_native.strip_markers(doc.markdown)[: args.chars]
text = text[: text.rfind("\n\n")] if "\n\n" in text else text   # cut at a paragraph boundary

parts = [TextPart(prompts.NATIVE_MODE),
         TextPart(prompts.context_block(f["file_name"], f["rel_path"], f["hints"], "benchmark excerpt", None)),
         TextPart("DOCUMENT TEXT:\n" + text)]
provider = OllamaProvider(model=args.model, num_ctx=8192, num_predict=6000)
result, meta = provider.generate(parts, ExtractionResult, prompts.SYSTEM)
result = fix_result(result)

golden = json.loads(Path("tests/golden/expected.json").read_text(encoding="utf-8")).get(f["file_name"], {})
anchors = [a for a in (_norm(x) for x in golden.get("anchors", [])) if a in _norm(text)]  # only those in the excerpt
found = sum(any(a in _norm(f"{e.source_ref or ''} | {e.text}") for e in result.exercises) for a in anchors)
latex_ok = sum(latex.validate(e.text)["ok"] for e in result.exercises)
print(json.dumps({"model": args.model, "excerpt_chars": len(text), **meta,
                  "exercises": len(result.exercises), "anchors_in_excerpt": len(anchors),
                  "anchors_found": found, "latex_valid": f"{latex_ok}/{len(result.exercises)}",
                  "with_solution": sum(bool(e.solution_text) for e in result.exercises),
                  "domains": [e.domain for e in result.exercises]}, ensure_ascii=False, indent=1))
for e in result.exercises[:3]:
    print(f"--- q{e.source_question_no} | {e.source_ref}\n{e.text[:350]}\n   [solution] {(e.solution_text or '')[:120]}")
