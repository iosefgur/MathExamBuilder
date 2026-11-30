"""LaTeX checks for exercise text (skill hebrew-math-latex, "Quality checks before saving")."""

from __future__ import annotations

import re

import latex2mathml.converter

_MATH = re.compile(r"\$\$(.+?)\$\$|\$(.+?)\$", re.DOTALL)


def math_segments(text: str) -> list[str]:
    return [m.group(1) if m.group(1) is not None else m.group(2) for m in _MATH.finditer(text)]


def validate(text: str) -> dict:
    """Return {"ok", "segments", "invalid": [{"latex", "error"}], "unpaired_dollar"}."""
    invalid = []
    segments = math_segments(text)
    for seg in segments:
        if seg.count("{") != seg.count("}"):
            invalid.append({"latex": seg[:120], "error": "unbalanced braces"})
            continue
        try:
            latex2mathml.converter.convert(seg)
        except Exception as e:  # noqa: BLE001 - any converter failure means Word conversion will fail too
            invalid.append({"latex": seg[:120], "error": f"{type(e).__name__}: {e}"[:160]})
    stripped = _MATH.sub("", text.replace("\\$", ""))
    unpaired = stripped.count("$") > 0
    return {"ok": not invalid and not unpaired, "segments": len(segments), "invalid": invalid,
            "unpaired_dollar": unpaired}


def plain_text(text: str) -> str:
    """Text without LaTeX, used for trigram search and embeddings."""
    t = _MATH.sub(" ", text)
    t = re.sub(r"[*_#>|`]+", " ", t)
    return re.sub(r"\s+", " ", t).strip()
