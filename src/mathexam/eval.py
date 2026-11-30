"""Golden-set evaluation of extraction quality.

tests/golden/expected.json:
  { "<file name>": { "anchors": ["distinctive phrase of exercise 1", ...], "note": "..." }, ... }
Each anchor is a short phrase that appears in exactly one expected exercise. An extracted exercise counts as a
true positive when it contains exactly one anchor. Boundary errors show up as:
  merged exercises  -> one extracted exercise contains 2+ anchors (it counts once; the others are missed)
  split exercises   -> extracted exercises with no anchor (false positives)

Usage (in the container):  python -m mathexam.eval [--golden tests/golden]
"""

from __future__ import annotations

import argparse
import json
import re
from pathlib import Path

from mathexam.db import connect
from mathexam.extract.latex import validate


def _norm(s: str) -> str:
    s = re.sub(r"\$[^$]*\$", " ", s or "")           # ignore math when matching anchors
    s = re.sub(r"[֑-ׇ]", "", s)            # niqqud / cantillation marks
    s = re.sub(r"[\"'״׳`*_\\]", "", s)
    s = re.sub(r"\s*([,:])\s*", r"\1 ", s)
    return re.sub(r"\s+", " ", s).strip()


def evaluate(golden_dir: Path) -> dict:
    expected = json.loads((golden_dir / "expected.json").read_text(encoding="utf-8"))
    files, tot = {}, {"tp": 0, "fp": 0, "fn": 0, "exercises": 0, "latex_ok": 0, "needs_review": 0}
    with connect() as conn:
        for name, spec in expected.items():
            st = conn.execute("SELECT status FROM source_files WHERE file_name = %s ORDER BY id LIMIT 1",
                              (name,)).fetchone()
            if not st or st["status"] not in ("extracted", "indexed"):
                files[name] = {"pending": True, "status": st["status"] if st else "not registered"}
                continue
            rows = conn.execute(
                "SELECT e.hebrew_latex_text, e.source_ref, e.needs_review FROM exercises e"
                " JOIN source_files f ON f.id = e.source_file_id WHERE f.file_name = %s ORDER BY e.ordinal",
                (name,)).fetchall()
            anchors = [_norm(a) for a in spec["anchors"]]
            partial = bool(spec.get("partial"))  # anchors cover only part of the file: unmatched rows aren't errors
            matched, tp, fp, merged = set(), 0, 0, 0
            for r in rows:
                hay = _norm(f"{r['source_ref'] or ''} | {r['hebrew_latex_text']}")
                hits = [i for i, a in enumerate(anchors) if a and a in hay]
                if not hits:
                    fp += 0 if partial else 1
                    continue
                if len(hits) > 1:
                    merged += 1
                new = [h for h in hits if h not in matched]
                if new:
                    tp += 1
                    matched.add(new[0])
                else:
                    fp += 1  # a second exercise matching an already-matched anchor (duplicate/split)
            fn = len(anchors) - len(matched)
            latex_ok = sum(validate(r["hebrew_latex_text"])["ok"] for r in rows)
            review = sum(r["needs_review"] for r in rows)
            f1 = (2 * tp / (2 * tp + fp + fn)) if (tp + fp + fn) else 1.0
            files[name] = {"expected": len(anchors), "partial": partial, "extracted": len(rows), "tp": tp, "fp": fp, "fn": fn,
                           "merged": merged, "f1": round(f1, 3), "latex_ok": latex_ok, "needs_review": review}
            for k, v in (("tp", tp), ("fp", fp), ("fn", fn), ("exercises", len(rows)), ("latex_ok", latex_ok),
                         ("needs_review", review)):
                tot[k] += v
    denom = 2 * tot["tp"] + tot["fp"] + tot["fn"]
    summary = {
        "boundary_f1": round(2 * tot["tp"] / denom, 3) if denom else 1.0,
        "latex_valid_pct": round(100 * tot["latex_ok"] / tot["exercises"], 1) if tot["exercises"] else 100.0,
        "needs_review_pct": round(100 * tot["needs_review"] / tot["exercises"], 1) if tot["exercises"] else 0.0,
        **tot,
    }
    return {"summary": summary, "files": files}


def main() -> None:
    ap = argparse.ArgumentParser()
    ap.add_argument("--golden", default="tests/golden")
    golden = Path(ap.parse_args().golden)
    result = evaluate(golden)
    last = golden / "last_scores.json"
    if last.exists():
        prev = json.loads(last.read_text(encoding="utf-8"))["summary"]
        result["previous"] = {k: prev.get(k) for k in ("boundary_f1", "latex_valid_pct", "needs_review_pct")}
    last.write_text(json.dumps(result, ensure_ascii=False, indent=2), encoding="utf-8")
    print(json.dumps(result, ensure_ascii=False, indent=2))


if __name__ == "__main__":
    main()
