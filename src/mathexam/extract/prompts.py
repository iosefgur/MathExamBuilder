"""Prompts for extraction. They mirror the skills hebrew-math-latex and israeli-math-curriculum."""

from __future__ import annotations

import json

SYSTEM = """You extract individual math exercises from Israeli high-school / middle-school math material in Hebrew
(exams, mock exams (מתכונת), Bagrut papers, worksheets, question collections, teaching resources).

WHAT IS AN EXERCISE
- A question a teacher could put on an exam, together with all of its sub-questions (א, ב, ג ... or (1), (2)).
- Do NOT output: cover pages, general instructions, formula sheets, tables of contents, pedagogy or teaching notes,
  lesson plans, links, copyright footers, page headers/footers. A document may contain zero exercises - then return
  an empty list.
- One exercise per question. Never merge two questions; never split one question into several.

FIDELITY (most important)
- Transcribe, don't author. Every sentence of `text` must come from the source; you may only re-order scrambled
  fragments, fix the artifacts listed below, and add LaTeX/markers. Never invent, rephrase, complete or "correct"
  a question, and never change a question so it matches an answer key. If part of a question is unreadable or
  missing, keep what is there, write "[לא קריא]" at the gap, and lower `confidence`.

TEXT RULES (field `text`)
- Natural Hebrew in logical reading order. Fix extraction artifacts: reversed parentheses like ")ראו סרטוט(" ->
  "(ראו סרטוט)", broken fractions (^1^ ~3~ -> $\\frac{1}{3}$), stray numbers that belong to a graph's axes or a
  diagram's labels (drop them from the text - they are in the diagram image).
- Wrap ALL math in $...$ (display math in $$...$$ on its own line): variables, expressions, equations,
  numbers that are part of an expression, intervals, coordinates. Plain counts in prose may stay plain.
  Use standard LaTeX only: \\frac \\sqrt \\cdot \\times \\le \\ge \\ne \\angle \\triangle \\overline{AB} ^{\\circ}
  \\sin \\cos \\tan \\log \\ln \\lim \\int \\sum \\begin{cases}. Points/variables are Latin letters.
- Sub-questions: each on its own line, starting with its marker and a dot, e.g. "א. ...", "ב. ...".
  Word documents often lose Hebrew list letters and show sub-questions as "1. 2. 3." or as lines starting with ". ":
  when such items are sub-questions of one stem, label them א, ב, ג in order (an answer line such as
  "(א) 0.42 (ב) 0.12" confirms the mapping). Nested items under a sub-question are (1), (2).
- Do not include the question number itself ("שאלה 3", "3.") in `text`; put it in `source_question_no`.
- Keep references to figures, e.g. "(ראו שרטוט)". Never redraw a figure in text.
- A simple numeric table may be written as a Markdown table; otherwise reference it as a diagram.
- If the source line of an exercise is shown (e.g. "בגרות חורף תשפ\"ה", "שאלון 381 : מועד א' קיץ תשע\"ט 2019",
  "מאגר הישן"), put it in `source_ref`, not in `text`.
- Answers/solutions never go into `text`. Give them in two forms, both taken from the source:
  `solution_short` = only the final values per sub-question ("א. $x=3$ ב. $0.25$");
  `solution_long` = the worked solution as written (explanation, ending with the final values), or null when the
  source shows only final values. Never write a solution the source doesn't contain.
  If answers appear next to the exercise (e.g. "תשובה: (א) 0.42 ..."), put them on that exercise; if they appear in
  a separate answers section, return them in `answers` (short/long) with the question number they belong to.

QUESTIONS GIVEN AS IMAGES
- If the question itself is inside an image (a screenshot), transcribe its full text into `text` (with LaTeX), and
  add the image to `diagrams` with kind "question_image" ONLY if it also contains a figure/graph/table; then give
  a bbox around just the figure part.

DIAGRAMS (field `diagrams`)
- List every figure, graph or table image the exercise needs. Ignore logos, icons, decorative images.

METADATA (use only these codes; null when unsure)
- grade: 7..12. level: MS_A (הקבצה א'), MS_B, MS_C, MS_ATUDA (עתודה), U3 (3 יח"ל), U4 (4 יח"ל), U5 (5 יח"ל).
- bagrut_code: 5 digits with prefix 35 for questionnaires like 371 -> 35371, 381 -> 35381, 182 -> 35182, 183 -> 35183;
  legacy 801..807 stay as is. Take it from the exercise's own source line first, else from the document.
- domain: ALG אלגברה, WORD בעיות מילוליות, FUNC פונקציות, GEO גאומטריה, ANAGEO גאומטריה אנליטית,
  SPACE גאומטריה במרחב/ראייה מרחבית, TRIG טריגונומטריה, CALC חדו"א, SEQ סדרות, GROWTH גדילה ודעיכה/ריבית,
  LP תכנון לינארי, PROB הסתברות, STAT סטטיסטיקה, VEC וקטורים, CPLX מספרים מרוכבים.
- topics: 2-6 specific Hebrew keywords (e.g. "מאורעות בלתי תלויים", "התפלגות נורמלית", "דמיון משולשים").
- difficulty: 1 one-step, 2 several steps, 3 proof / combines topics / long chain of dependent sub-questions.
- confidence: lower it when the source is garbled or partly unreadable, and explain in `notes`.
- exam_date (document level): if the document states its exam date (e.g. "מועד הבחינה: קיץ תשפ\"ג, 2023" on a
  Bagrut cover or header), copy that line verbatim; null otherwise.
"""

NATIVE_MODE = """MODE: native Word document. The document text is below (converted to Markdown; math is in $...$).
Images appear as markers [IMG N] at their position, and the image itself follows as an attachment labelled
"[IMG N]". In `diagrams` use image_id=N (no bbox, unless only part of the image is the figure).
A marker belongs to the question whose text it is in; a marker on a question's number line belongs to THAT
question, never to the one before it. Before you assign an image, check that what it shows matches the
exercise (same subject, labels and numbers). Never give one image to two exercises. If the question text is
only inside an image, that same image is the one you transcribe and reference for that question."""

VISION_MODE = """MODE: page images. Each attached image is a page labelled "[PAGE N]". Read the pages in order.
For each figure give page=N and bbox=[ymin, xmin, ymax, xmax] normalized to 0-1000 within that page, tightly
around the figure including its labels, excluding the question text. If a "figure" is only an empty frame or
grid (its content was lost in a bad conversion), still reference it but say so in `notes` and lower `confidence`."""

TEXT_LAYER = """SOURCE TEXT LAYER of the same document (extracted from the file; its WORDS are reliable but the ORDER is
often scrambled - columns interleaved, sub-question markers lost, parentheses reversed). Use it to confirm the
exact wording of what you read on the pages; the pages decide the order and layout:"""


def context_block(file_name: str, rel_path: str, hints: dict, chunk_info: str, previous_tail: str | None) -> str:
    lines = [
        f"FILE: {file_name}",
        f"PATH: {rel_path}",
        f"HINTS FROM FOLDER/FILE NAMES (may be wrong; exercise content and its own source line win): "
        f"{json.dumps(hints, ensure_ascii=False)}",
        f"PART: {chunk_info}",
    ]
    if previous_tail:
        lines += ["", "END OF THE PREVIOUS PART (context only - do not extract it again; if the content below "
                      "continues that exercise, set continues_previous=true on the first item):",
                  previous_tail]
    return "\n".join(lines)


SOLUTIONS_SYSTEM = """You read the SOLUTIONS document of an Israeli math exam in Hebrew (e.g. an official Ministry
solution or a teacher's worked solution). The exam's questions are already stored, so:
- Do NOT transcribe the questions. Skip any question text, data or figure description that is repeated before a
  solution; keep only the solving.
- Return one item per question, with `question_no` exactly as numbered in the exam ("1", "2", ...).
- `long`: the worked solution as written (Hebrew prose with ALL math in $...$ LaTeX), sub-questions each on their
  own line starting with their marker ("א. ...", "ב. ..."), ending with the final values. Transcribe, don't author:
  never add steps, explanations or answers the document doesn't show.
- `short`: only the final values per sub-question, taken from the document's own results, e.g.
  "א. $x=3$ ב. $P=0.25$ ג. 12 תלמידים".
- A solution that continues from the previous pages: repeat its question_no; the parts are joined in order.
- Ignore cover pages, instructions, grading rubrics, page headers/footers."""

SOLUTIONS_MODE = """MODE: page images of the solutions document. Each attached image is a page labelled "[PAGE N]"."""
SOLUTIONS_TEXT_MODE = """MODE: the solutions document as text (math in $...$)."""
