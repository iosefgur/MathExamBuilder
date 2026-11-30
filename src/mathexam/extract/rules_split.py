"""Rule-based splitter for well-structured Word collections (no LLM).

Works on Pandoc Markdown (math already in $...$, images as [IMG N]). It recognizes:
- question starts: a numbered item or a bold number whose heading is a source line
  ("שאלון 381 : מועד א' קיץ תשע"ט 2019", "מאגר הישן", "בגרות חורף תשפ"ה") or "**N.** <question text>"
- section headings: a short all-bold numbered line with no source keywords ("**2. מאורעות תלויים**") -> topic hint
- sub-questions: numbered list items inside a question -> א. ב. ג. (Word list letters are lost in Pandoc)
- answers: "תשובה:" lines -> solution_text
split() returns (exercises, stats). Use the result only when stats["confident"] is true; otherwise
stats["rejected_because"] says why, and the caller uses the LLM route.
"""

from __future__ import annotations

import re
from dataclasses import dataclass, field

HEB_LETTERS = "אבגדהוזחטיכלמנסעפצקרשת"
SOURCE_WORDS = re.compile(r"שאלון|מאגר|בגרות|מועד|מתכונת|נבצרים|חורף|קיץ")
_NUM_ITEM = re.compile(r"^(\d{1,3})\.\s+(.*)$")                    # "7.  text" (Pandoc ordered list)
_BOLD_NUM = re.compile(r"^\*\*\s*(\d{1,3})\.\s*(.*?)$")            # "**7. text**" / "**7.** text"
_ANSWER = re.compile(r"^\**\s*תשובה\s*:?\s*\**\s*:?\s*(.*)$")
_ANSWERS_SECTION = re.compile(r"^\**\s*(תשובות|פתרונות)\s*:?\s*\**\s*:?\s*$")
MIN_AVG_TEXT = 80          # average characters of real text per question (screenshot questions fail this)
_IMG = re.compile(r"\[IMG (\d+)\]")


@dataclass
class RuleExercise:
    number: str
    source_ref: str | None = None
    section: str | None = None
    lines: list[str] = field(default_factory=list)
    sub_count: int = 0
    solution: list[str] = field(default_factory=list)

    @property
    def text(self) -> str:
        return "\n".join(l for l in self.lines if l).strip()

    @property
    def image_ids(self) -> list[int]:
        return [int(x) for x in _IMG.findall(self.text)]


def _clean(line: str) -> str:
    line = re.sub(r"^\s*>\s?", "", line)                 # blockquote markers
    line = line.replace("\\\"", "\"").replace("\\'", "'")
    line = re.sub(r"\\$", "", line.rstrip())             # Pandoc hard line breaks
    return line.strip()


def _unbold(s: str) -> str:
    return re.sub(r"\*+", "", s).strip(" :")


def _is_section_heading(rest: str, raw: str) -> bool:
    words = _unbold(rest).split()
    return (raw.strip().startswith("**") and raw.strip().endswith("**") and 0 < len(words) <= 5
            and not SOURCE_WORDS.search(rest) and not re.search(r"[?$]", rest))


def split(md: str) -> tuple[list[RuleExercise], dict]:
    exercises: list[RuleExercise] = []
    section: str | None = None
    cur: RuleExercise | None = None
    unassigned_chars = 0
    answers_section = False
    for raw in md.split("\n"):
        line = _clean(raw)
        if not line:
            continue
        if _ANSWERS_SECTION.match(line):
            answers_section, cur = True, None  # a separate answers section: no more questions after this
            continue
        if answers_section:
            unassigned_chars += len(line)
            continue
        m_bold, m_num = _BOLD_NUM.match(line), _NUM_ITEM.match(line)
        start = m_bold or m_num
        if start:
            num, rest = start.group(1), start.group(2)
            if m_bold and _is_section_heading(rest, line):
                section, cur = _unbold(rest), None
                continue
            heading = _unbold(rest)
            is_source = bool(SOURCE_WORDS.search(heading)) and len(heading) < 90
            # an unbolded numbered item that continues the question numbering (and not the sub-question
            # numbering) starts a new question, e.g. "15. בכד יש 5 כדורים..." after question 14
            continues_numbering = (cur is not None and int(num) == int(cur.number) + 1
                                   and int(num) != cur.sub_count + 1)
            if m_bold or is_source or continues_numbering:  # a new question
                cur = RuleExercise(number=num, section=section)
                exercises.append(cur)
                if is_source:
                    cur.source_ref = re.sub(r"\s+", " ", heading)
                elif heading:
                    cur.lines.append(re.sub(r"^\*\*\s*\d+\.\s*\*\*\s*", "", line).replace("**", "").strip())
                continue
            if cur is not None:  # a numbered item inside a question = sub-question
                letter = HEB_LETTERS[cur.sub_count] if cur.sub_count < len(HEB_LETTERS) else str(cur.sub_count + 1)
                cur.sub_count += 1
                cur.lines.append(f"{letter}. {rest.strip()}")
                continue
        if cur is None:
            unassigned_chars += len(line)
            continue
        if m := _ANSWER.match(line):
            cur.solution.append(m.group(1).replace("**", "").strip())
            continue
        if re.match(rf"^[{HEB_LETTERS}]\.\s", line):
            cur.sub_count += 1
        cur.lines.append(line.replace("**", ""))

    exercises = [e for e in exercises if e.text]
    total = sum(len(e.text) for e in exercises) + unassigned_chars
    real_text = [len(_IMG.sub("", e.text).strip()) for e in exercises]
    stats = {"exercises": len(exercises), "with_source_ref": sum(bool(e.source_ref) for e in exercises),
             "with_solution": sum(bool(e.solution) for e in exercises),
             "coverage": round(sum(len(e.text) for e in exercises) / total, 3) if total else 0.0,
             "sections": len({e.section for e in exercises if e.section}),
             "avg_text_chars": round(sum(real_text) / len(real_text)) if real_text else 0,
             "numbering_gaps": _numbering_gaps(exercises), "answers_section": answers_section}
    # confidence gate: enough questions with real text, most of the text assigned, numbering without gaps
    reasons = []
    if stats["exercises"] < 5:
        reasons.append("fewer than 5 questions")
    if stats["coverage"] < 0.7:
        reasons.append("less than 70% of the text assigned")
    if stats["avg_text_chars"] < MIN_AVG_TEXT:
        reasons.append("questions are mostly images")
    if stats["numbering_gaps"]:
        reasons.append(f"numbering gaps {stats['numbering_gaps'][:5]}")
    stats["confident"], stats["rejected_because"] = not reasons, reasons
    return exercises, stats


def _numbering_gaps(exercises: list[RuleExercise]) -> list[str]:
    """Within each section, question numbers should run 1, 2, 3...; report where they don't."""
    gaps, prev, prev_section = [], 0, object()
    for e in exercises:
        n = int(e.number)
        if e.section != prev_section:
            prev, prev_section = 0, e.section
        if n != prev + 1:
            gaps.append(f"{e.section or '-'}: {prev}->{n}")
        prev = n
    return gaps
