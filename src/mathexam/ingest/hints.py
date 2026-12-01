"""Curriculum hints parsed from folder and file names (skill: israeli-math-curriculum).

These are hints for the tagging step, not facts. Later path segments (the file name)
override earlier ones (folders), and every Bagrut code that was seen is kept in `bagrut_candidates`.
"""

from __future__ import annotations

import re
from pathlib import PurePosixPath

from mathexam.ingest.exam_date import merge_keywords, parse_exam_date

# 3-digit questionnaire numbers that get the '35' prefix, and old codes kept as they are.
KNOWN3_PREFIXED = {"172", "173", "182", "183", "371", "372", "381", "382",
                   "471", "472", "481", "482", "571", "572", "581", "582"}
LEGACY3 = {"801", "802", "803", "804", "805", "806", "807"}

_CODE = re.compile(r"(?<![\d.])(\d{3}|\d{5,6})(?![\d.])")
_LEVEL = re.compile(r"(?<!\d)([345])\s*יח(?:[\"״]?ל|ידות)")
_HEB = "א-ת"
_GRADES = [  # (pattern, grade); the Hebrew-letter boundaries stop matches inside words
    # an optional "ל" prefix ("ליא" = "for יא") is allowed; other prefixes aren't (e.g. "היא" is a word)
    (rf"(?<![{_HEB}])ל?י[\"״]?ב(?![{_HEB}])", 12),
    (rf"(?<![{_HEB}])ל?י[\"״]?א(?![{_HEB}])", 11),
    (rf"(?<![{_HEB}])י['׳](?![{_HEB}])", 10),
    (rf"(?<![{_HEB}])ט['׳](?![{_HEB}])", 9),
    (rf"(?<![{_HEB}])ח['׳](?![{_HEB}])", 8),
    (rf"(?<![{_HEB}])ז['׳](?![{_HEB}])", 7),
    (rf"כיתה\s+([זחט])(?![{_HEB}])", None),
]
_GREG_YEARS = re.compile(r"(20\d\d)\s*[_\-]\s*(20\d\d)")
_HEB_YEAR = re.compile(rf"(?<![{_HEB}])תש[\"״]?([עפצ])[\"״]?([א-ט])?(?![{_HEB}])")
_GEMATRIA = {c: i + 1 for i, c in enumerate("אבגדהוזחט")} | {"ע": 70, "פ": 80, "צ": 90}
_SOURCE_TYPES = [  # first match wins (more specific first)
    ("מתכונת", "MOCK"),
    ("אוסף", "COLLECTION"),  # before בגרות: "אוסף שאלות בגרות" is a collection, not an exam
    ("בגרות", "BAGRUT"), ("מועד חורף", "BAGRUT"), ("מועד קיץ", "BAGRUT"),
    ("עבודה להגשה", "WORKSHEET"), ("דף עבודה", "WORKSHEET"), ("דפי עבודה", "WORKSHEET"),
    ("משאבי הוראה", "TEACHING"), ("מיקוד", "TEACHING"),
    ("מבחן", "EXAM"), ("mivhanim", "EXAM"), ("בוחן", "EXAM"),
]


def normalize_bagrut(token: str) -> str | None:
    if len(token) == 6 and token.startswith("035"):
        token = token[1:]
    if len(token) == 5 and token.startswith("35"):
        return token
    if token in KNOWN3_PREFIXED:
        return "35" + token
    if token in LEGACY3:
        return token
    return None


def _school_year(text: str) -> str | None:
    if m := _GREG_YEARS.search(text):
        return f"{m.group(1)}-{m.group(2)}"
    if m := _HEB_YEAR.search(text):
        h = 5000 + 700 + _GEMATRIA[m.group(1)] + (_GEMATRIA[m.group(2)] if m.group(2) else 0)
        start = h - 3761
        return f"{start}-{start + 1}"
    return None


def _grade(text: str) -> int | None:
    for pattern, grade in _GRADES:
        if m := re.search(pattern, text):
            return grade if grade else {"ז": 7, "ח": 8, "ט": 9}[m.group(1)]
    return None


IGNORED_FOLDERS = {"nas"}   # technical folders under the library root, not curriculum keywords


def parse_hints(rel_path: str) -> dict:
    """Parse hints from a POSIX rel_path such as '371/מתכונת 1 - שאלון 371.docx'.

    Besides the curriculum hints, `keywords` lists the folder names (e.g. "שאלון 173", "בגרויות 172"),
    and `exam_date` the exam session found in the file or folder names (e.g. "בגרות חורף תשפג 2023").
    """
    parts = list(PurePosixPath(rel_path).parts)
    if parts:
        parts[-1] = PurePosixPath(parts[-1]).stem  # drop the extension from the file name
    folders = [p for p in parts[:-1] if p.lower() not in IGNORED_FOLDERS]
    hints: dict = {}
    candidates: list[str] = []
    for seg in parts:  # root → file: later segments override earlier ones
        seg_codes = [c for c in (normalize_bagrut(t) for t in _CODE.findall(seg)) if c]
        for c in seg_codes:
            if c not in candidates:
                candidates.append(c)
        if seg_codes:
            hints["bagrut_code"] = seg_codes[0]
        if m := _LEVEL.search(seg):
            hints["level"] = f"U{m.group(1)}"
        if (g := _grade(seg)) is not None:
            hints["grade"] = g
        if y := _school_year(seg):
            hints["school_year"] = y
        for kw, st in _SOURCE_TYPES:
            if kw in seg:
                hints["source_type"] = st
                break
    if candidates:
        hints["bagrut_candidates"] = candidates
    if keywords := merge_keywords(folders):
        hints["keywords"] = keywords
    for seg in reversed(parts):  # the file name first, then the closest folder
        if d := parse_exam_date(seg):
            hints["exam_date"] = d
            break
    return hints
