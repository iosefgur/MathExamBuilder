"""Repairs applied to LLM output before it's stored."""

from __future__ import annotations

import re

from mathexam.extract.schema import ExtractionResult

# A LaTeX backslash that wasn't escaped in JSON turns into a control character: "\frac" -> "\x0c" + "rac".
_ALWAYS = {"\x0c": "\\f", "\x08": "\\b", "\x0b": "\\v", "\x07": "\\a"}
# \t, \r, \n are legitimate whitespace in prose, so they're only restored inside math, before a letter.
_MATH = re.compile(r"\$\$.+?\$\$|\$.+?\$", re.DOTALL)
_IN_MATH = {"\t": "\\t", "\r": "\\r", "\n": "\\n"}


def fix_latex_escapes(s: str | None) -> str | None:
    if not s:
        return s
    for bad, good in _ALWAYS.items():
        s = s.replace(bad, good)

    def repair(m: re.Match) -> str:
        seg = m.group(0)
        for bad, good in _IN_MATH.items():
            seg = re.sub(re.escape(bad) + r"(?=[A-Za-z])", lambda _: good, seg)
        return seg

    return _MATH.sub(repair, s)


def fix_result(r: ExtractionResult) -> ExtractionResult:
    for e in r.exercises:
        e.text = fix_latex_escapes(e.text) or ""
        e.solution_short = fix_latex_escapes(e.solution_short)
        e.solution_long = fix_latex_escapes(e.solution_long)
    for a in r.answers:
        fix_answer(a)
    return r


def fix_answer(a):
    a.short = fix_latex_escapes(a.short)
    a.long = fix_latex_escapes(a.long)
    return a
