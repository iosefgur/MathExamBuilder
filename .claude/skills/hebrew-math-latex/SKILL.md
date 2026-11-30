---
name: hebrew-math-latex
description: Formatting rules for mixed RTL Hebrew prose + LTR LaTeX math in extracted exercises (delimiters, \text{} for Hebrew inside math, sub-question markers, diagrams, what Word OMML conversion supports). Use when extracting, correcting, validating or reviewing exercise text, or when a compiled .docx shows broken equations or reversed Hebrew.
---

# Hebrew + LaTeX Exercise Text Conventions

## Fidelity comes first
Transcribe, don't author.
- **Allowed changes:** reorder scrambled fragments, fix the extraction artifacts listed below, and add LaTeX and sub-question markers.
- **Never** rephrase, complete or "correct" a question, and never change it to match an answer key.
- **Unreadable parts:** write `[לא קריא]` at the gap, lower the confidence, and leave the exercise in review.
- **Degraded sources:** exercises from scrambled sources (PDF-to-Word conversions) are always flagged for review. Check their wording against the rendered page.

The stored field `hebrew_latex_text` is Markdown-like plain text. These rules make sure it can be searched, shown with KaTeX, and converted to Word OMML (latex2mathml → MML2OMML.XSL).

## Delimiters
- Inline math: `$...$`. Display math: `$$...$$` on its own line.
- **All** math goes inside delimiters: variables, numbers that belong to an expression, equations, intervals, coordinates and units in formulas. A plain number in prose ("3 תלמידים") can stay as it is.
- Never put a `$` inside Hebrew words. Never nest delimiters.
- Write currency as `\$` inside math, or as "דולר" or "₪" in prose.

## Hebrew inside math
- Use `\text{...}` only for short labels, for example `$S_{\text{משולש}}$`. Prefer to keep Hebrew outside the math.
- Don't write Hebrew letters as variable names. Points and variables are Latin (A, B, x).

## Sub-questions
- Each sub-question starts its own line with its marker exactly as in the source: `א.` `ב.` `ג.`, or `(1)` `(2)`, or `1.` `2.`
- Nested markers (`א.` then `(1)`) are indented by the line structure only. Don't use Markdown lists.
- Store the points for each sub-question separately (`sub_points`) when the source shows them. Don't put them in the text.

## LaTeX subset (what the Word conversion handles reliably)
Allowed: `\frac \sqrt[n]{} ^ _ \cdot \times \div \pm \le \ge \ne \approx \infty \angle \triangle \parallel \perp \sim \cong \overline{AB} \vec{} \sin \cos \tan \log \ln \lim \int \sum \left( \right) \begin{cases} \text{} \circ \%`
Avoid: `\begin{tikzpicture}`, `\begin{align}` (use several `$$` lines instead), macros you define yourself, `\displaystyle` everywhere, `\mathbb` for anything except ℝ/ℕ.
Degrees: `$60^{\circ}$`. Angle: `$\angle ABC$`. Segment: `$\overline{AB}$` or plain `$AB$`.

## Diagrams, tables and graphs
- Never redraw them as ASCII art or LaTeX. Refer to the attached image: `(ראה שרטוט)`.
- Tables that are mostly numbers can be written as a Markdown table if they're simple. Otherwise attach them as an image.
- Each exercise has `diagrams[]`, ordered as they appear in the source.

## Quality checks before saving
1. Every `$` is paired, and `$$` is on its own line.
2. Each math segment can be converted (`validate_latex` tool) without errors.
3. The Hebrew reads in logical order, not reversed. Reversed text from a PDF layer shows up as backwards words like "האוושמ".
4. The question number from the source ("שאלה 3") is removed from the text and stored in `source_question_no`.
5. Questions that continue onto the next page or column are merged into one exercise.
