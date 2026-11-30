"""Normalize LLM metadata to the canonical codes (skill: israeli-math-curriculum)."""

from __future__ import annotations

import re

from mathexam.ingest.hints import normalize_bagrut

LEVELS = {"MS_A", "MS_B", "MS_C", "MS_ATUDA", "U3", "U4", "U5"}
DOMAINS = {"ALG", "WORD", "FUNC", "GEO", "ANAGEO", "SPACE", "TRIG", "CALC", "SEQ", "GROWTH", "LP",
           "PROB", "STAT", "VEC", "CPLX"}
DOMAIN_SYNONYMS = {
    "אלגברה": "ALG", "בעיות מילוליות": "WORD", "פונקציות": "FUNC", "גאומטריה": "GEO", "גיאומטריה": "GEO",
    "גאומטריה אנליטית": "ANAGEO", "גיאומטריה אנליטית": "ANAGEO", "גאומטריה במרחב": "SPACE",
    "ראייה מרחבית": "SPACE", "טריגונומטריה": "TRIG", 'חדו"א': "CALC", "חדוא": "CALC", "סדרות": "SEQ",
    "גדילה ודעיכה": "GROWTH", "תכנון לינארי": "LP", "הסתברות": "PROB", "סטטיסטיקה": "STAT",
    "וקטורים": "VEC", "מספרים מרוכבים": "CPLX",
}
DOMAIN_LABELS = {
    "ALG": "אלגברה", "WORD": "בעיות מילוליות", "FUNC": "פונקציות", "GEO": "גאומטריה",
    "ANAGEO": "גאומטריה אנליטית", "SPACE": "גאומטריה במרחב", "TRIG": "טריגונומטריה", "CALC": 'חדו"א',
    "SEQ": "סדרות", "GROWTH": "גדילה ודעיכה", "LP": "תכנון לינארי", "PROB": "הסתברות", "STAT": "סטטיסטיקה",
    "VEC": "וקטורים", "CPLX": "מספרים מרוכבים",
}
# Prefixes of the review reasons that resolve() produces; re-tagging replaces exactly these.
TAG_REASON_PREFIXES = ("unknown questionnaire code", "level ", "grade ", "domain missing")
SOURCE_TYPES ={"EXAM", "MOCK", "BAGRUT", "WORKSHEET", "COLLECTION", "TEACHING"}


def level(value) -> str | None:
    if not value:
        return None
    v = str(value).strip().upper()
    if v in LEVELS:
        return v
    if m := re.search(r"([345])", v):
        return f"U{m.group(1)}"
    return None


def domain(value) -> str | None:
    if not value:
        return None
    v = str(value).strip()
    return v.upper() if v.upper() in DOMAINS else DOMAIN_SYNONYMS.get(v)


def grade(value) -> int | None:
    try:
        g = int(value)
    except (TypeError, ValueError):
        return None
    return g if 7 <= g <= 12 else None


def bagrut(value) -> str | None:
    if not value:
        return None
    digits = re.findall(r"\d{3,6}", str(value))
    return next((c for c in (normalize_bagrut(d) for d in digits) if c), None)


def difficulty(value) -> int | None:
    try:
        d = int(value)
    except (TypeError, ValueError):
        return None
    return d if 1 <= d <= 3 else None


def load_ref_bagrut(conn) -> dict[str, dict]:
    return {r["code"]: r for r in conn.execute("SELECT code, level, verified, typical_grade FROM ref_bagrut")}


def resolve(ex_meta: dict, hints: dict, ref_bagrut: dict[str, dict]) -> tuple[dict, list[str]]:
    """Merge exercise metadata with file hints. Returns (fields, review_reasons).

    The exercise's own values win (a collection mixes questionnaires); file hints fill the gaps.
    A known questionnaire code determines the level, and its typical_grade (if set) the grade.
    """
    reasons: list[str] = []
    code = bagrut(ex_meta.get("bagrut_code")) or bagrut(hints.get("bagrut_code"))
    lvl = level(ex_meta.get("level")) or level(hints.get("level"))
    grd = grade(ex_meta.get("grade")) or grade(hints.get("grade"))
    if code:
        ref = ref_bagrut.get(code)
        if ref is None:
            reasons.append(f"unknown questionnaire code {code}")
        else:
            if lvl and lvl != ref["level"]:
                reasons.append(f"level {lvl} conflicts with questionnaire {code} ({ref['level']})")
            lvl = ref["level"]  # unverified seed codes are still used; ref_bagrut.verified tracks the check
            if ref.get("typical_grade"):
                grd = ref["typical_grade"]
    if grd and lvl:
        middle_school = lvl.startswith("MS_")
        if middle_school != (grd <= 9):
            reasons.append(f"grade {grd} doesn't fit level {lvl}")
    dom = domain(ex_meta.get("domain"))
    if dom is None:
        reasons.append("domain missing or not a known code")
    fields = {
        "grade": grd,
        "level": lvl,
        "bagrut_code": code,
        "domain": dom,
        "topics": [t.strip() for t in (ex_meta.get("topics") or []) if t and t.strip()][:8],
        "difficulty": difficulty(ex_meta.get("difficulty")),
    }
    return fields, reasons
