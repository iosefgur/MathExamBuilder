"""Exam session dates from Hebrew text: 'מועד הבחינה: קיץ תשפ"ג, 2023' -> summer 2023.

Used on the document header, on each exercise's own source line ("שאלון 371: מועד חורף תשפ"ג 2023")
and on file names ("בגרות חורף תשפג 2023.pdf"). Bagrut sessions (winter = Jan-Feb, summer = May-July)
both fall in the second civil year of the Hebrew year: תשפ"ג (5783) -> 2023.
"""

from __future__ import annotations

import re

_HEB = "א-ת"
SEASONS = ("קיץ", "חורף", "אביב", "סתיו")
_SEASON = re.compile(rf"(?<![{_HEB}])(?:ב|ה|ו)?({'|'.join(SEASONS)})(?![{_HEB}])")
_HEB_YEAR = re.compile(rf"(?<![{_HEB}])ה?תש[\"״']?([עפצ])[\"״']?([א-ט])?(?![{_HEB}])")
_GREG_YEAR = re.compile(r"(?<![\d.])(19[89]\d|20[0-4]\d)(?![\d.])")
_MOED = re.compile(rf"מועד\s+([אבג])['׳]?(?![{_HEB}])|(מיוחד|נבצרים)")
_UNTIL = re.compile(rf"(?<![{_HEB}])עד\s*$")   # "בגרויות 371 עד תשפו חורף" is a range (but "מועד" isn't)
_MONTHS = {"ינואר": "חורף", "פברואר": "חורף", "מרץ": "חורף", "אפריל": "חורף",
           "מאי": "קיץ", "יוני": "קיץ", "יולי": "קיץ", "אוגוסט": "קיץ"}
_MONTH = re.compile(rf"(?<![{_HEB}])({'|'.join(_MONTHS)})(?![{_HEB}])")
_GEMATRIA = {c: i + 1 for i, c in enumerate("אבגדהוזחט")} | {"ע": 70, "פ": 80, "צ": 90}
WINDOW = 45                          # characters around a season word in which its year is looked for


def _hebrew_year(m: re.Match) -> tuple[int, str]:
    """(civil year of the Bagrut sessions, display form like 'תשפ"ג')."""
    tens, units = m.group(1), m.group(2)
    h = 5700 + _GEMATRIA[tens] + (_GEMATRIA[units] if units else 0)
    label = f'תש{tens}"{units}' if units else f'תש"{tens}'
    return h - 3760, label


def _years(text: str) -> tuple[int | None, str | None]:
    heb = next((m for m in _HEB_YEAR.finditer(text) if not _UNTIL.search(text[:m.start()])), None)
    greg = next((m for m in _GREG_YEAR.finditer(text) if not _UNTIL.search(text[:m.start()])), None)
    civil, label = _hebrew_year(heb) if heb else (None, None)
    if greg:  # an explicit civil year wins
        civil = int(greg.group(1))
    return civil, label


def parse_exam_date(text: str | None) -> dict | None:
    """{"season": "קיץ", "year": 2023, "hebrew_year": 'תשפ"ג', "moed": "א"} or None.

    A season word needs a year within WINDOW characters. Without a season word, a year is accepted only
    on a line that says it is the exam date ("מועד הבחינה" / "מועד").
    """
    if not text:
        return None
    text = re.sub(r"[\t ]+", " ", text.replace("\\", ""))
    for m in _SEASON.finditer(text):
        if _UNTIL.search(text[:m.start()]):
            continue
        lo, hi = max(0, m.start() - WINDOW), m.end() + WINDOW
        line_lo = text.rfind("\n", 0, m.start()) + 1
        line_hi = text.find("\n", m.end())
        window = text[max(lo, line_lo):min(hi, line_hi if line_hi != -1 else hi)]
        year, heb = _years(window)
        if year is None:
            continue
        moed = _MOED.search(window)
        return {"season": m.group(1), "year": year, "hebrew_year": heb,
                "moed": (moed.group(1) or moed.group(2)) if moed else None}
    for line in text.splitlines():
        if "מועד" in line:
            year, heb = _years(line)
            if year is not None:
                moed = _MOED.search(line)
                moed = (moed.group(1) or moed.group(2)) if moed else None
                # no season word: a month names it; else Bagrut "מועד א/ב/ג/מיוחד" is the summer session
                # (the winter session is always called "חורף")
                month = _MONTH.search(line)
                season = _MONTHS[month.group(1)] if month else ("קיץ" if moed in {"א", "ב", "ג", "מיוחד"} else None)
                return {"season": season, "year": year, "hebrew_year": heb, "moed": moed}
    return None


def date_keywords(d: dict | None) -> list[str]:
    """Search keywords for a date, e.g. ['קיץ 2023', 'קיץ תשפ"ג', '2023', 'תשפ"ג']."""
    if not d or not d.get("year"):
        return []
    out = []
    if d.get("season"):
        out.append(f"{d['season']} {d['year']}")
        if d.get("hebrew_year"):
            out.append(f"{d['season']} {d['hebrew_year']}")
    out.append(str(d["year"]))
    if d.get("hebrew_year"):
        out.append(d["hebrew_year"])
    return out


def merge_keywords(*lists) -> list[str]:
    out: list[str] = []
    for lst in lists:
        for k in lst or []:
            k = re.sub(r"\s+", " ", str(k)).strip()
            if k and k not in out:
                out.append(k)
    return out
