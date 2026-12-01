"""Phase 5: render exercises into an RTL Hebrew .docx with native (OMML) Word equations.

Pure rendering, no database: `build_exam_docx(questions, header, path)` takes plain dicts.
The DB-facing entry point is `mathexam.exam_compiler.compile_exam`.

Text format (skill hebrew-math-latex): one paragraph per line, `$...$` inline math, `$$...$$` display math
on its own line, sub-question markers at line start, simple Markdown tables. LaTeX goes
latex2mathml -> MathML -> MML2OMML.XSL -> OMML. A segment that fails is written as plain LaTeX text and counted.
"""

from __future__ import annotations

import copy
import re
from dataclasses import dataclass, field
from functools import lru_cache
from pathlib import Path

import latex2mathml.converter
from docx import Document
from docx.enum.text import WD_BREAK
from docx.oxml import OxmlElement
from docx.oxml.ns import qn
from docx.shared import Cm, Emu, Pt
from lxml import etree

from mathexam.config import get_settings

FONT = "David"
BODY_PT = 12
MATH_NS = "http://schemas.openxmlformats.org/officeDocument/2006/math"

# Math delimiters; an escaped \$ is never a delimiter (it is a literal dollar sign, also inside math).
_MATH = re.compile(r"(?<!\\)\$\$(.+?)(?<!\\)\$\$|(?<!\\)\$(.+?)(?<!\\)\$", re.DOTALL)
# Sub-question markers at line start: א.  א'.  (1)  1.  (א)
_SUB = re.compile(r"^\s*(?:(?P<heb>[א-ת])['׳]?\.|\((?P<num>\d{1,2})\)|(?P<dot>\d{1,2})\.|\((?P<pheb>[א-ת])\))\s")
_TABLE_SEP = re.compile(r"^\s*\|?\s*:?-{2,}:?\s*(\|\s*:?-{2,}:?\s*)*\|?\s*$")


# ------------------------------------------------------------------ LaTeX -> OMML
@lru_cache(maxsize=1)
def _xslt() -> etree.XSLT:
    """MML2OMML.XSL compiled once per process."""
    return etree.XSLT(etree.parse(str(get_settings().mml2omml_xsl)))


def latex_to_omml(latex: str) -> etree._Element:
    """One LaTeX segment -> an <m:oMath> element. Raises on any conversion failure."""
    latex = latex.strip()
    if not latex:
        raise ValueError("empty math")
    if latex.count("{") != latex.count("}"):
        raise ValueError("unbalanced braces")
    mathml = latex2mathml.converter.convert(latex)
    result = _xslt()(etree.fromstring(mathml.encode("utf-8")))
    root = result.getroot()
    if root is None:
        raise ValueError("XSL produced nothing")
    if root.tag != f"{{{MATH_NS}}}oMath":
        found = root.find(f".//{{{MATH_NS}}}oMath")
        if found is None:
            raise ValueError(f"unexpected XSL output <{root.tag}>")
        root = found
    return root


# ------------------------------------------------------------------ low-level XML helpers
def _set_rtl_run(run, bold: bool = False, size: float | None = None, rtl: bool = True):
    """Write the run properties from scratch, in schema order (Word rejects out-of-order rPr children)."""
    r = run._r
    old = r.find(qn("w:rPr"))
    if old is not None:
        r.remove(old)
    rpr = OxmlElement("w:rPr")
    fonts = OxmlElement("w:rFonts")
    for attr in ("w:ascii", "w:hAnsi", "w:cs"):
        fonts.set(qn(attr), FONT)
    rpr.append(fonts)
    if bold:
        rpr.append(OxmlElement("w:b"))
        rpr.append(OxmlElement("w:bCs"))
    if size:
        for tag in ("w:sz", "w:szCs"):
            el = OxmlElement(tag)
            el.set(qn("w:val"), str(int(size * 2)))
            rpr.append(el)
    if rtl:
        rpr.append(OxmlElement("w:rtl"))
    r.insert(0, rpr)


def _bidi(paragraph, center: bool = False, indent_cm: float = 0.0, keep_next: bool = False,
          space_after_pt: float | None = None):
    """Make a paragraph right-to-left. Never uses jc=left/right (their meaning flips in bidi paragraphs)."""
    ppr = paragraph._p.get_or_add_pPr()
    if ppr.find(qn("w:bidi")) is None:
        ppr.append(OxmlElement("w:bidi"))
    if indent_cm:
        # In a bidi paragraph w:left is the leading (right-hand) edge. Schema order: bidi, spacing, ind, jc.
        ind = OxmlElement("w:ind")
        ind.set(qn("w:left"), str(int(indent_cm * 567)))
        ppr.append(ind)
    if center:
        jc = OxmlElement("w:jc")
        jc.set(qn("w:val"), "center")
        ppr.append(jc)
    if keep_next:
        paragraph.paragraph_format.keep_with_next = True
    if space_after_pt is not None:
        paragraph.paragraph_format.space_after = Pt(space_after_pt)
    return paragraph


def _field(paragraph, instr: str):
    fld = OxmlElement("w:fldSimple")
    fld.set(qn("w:instr"), instr)
    r = OxmlElement("w:r")
    t = OxmlElement("w:t")
    t.text = "1"
    r.append(t)
    fld.append(r)
    paragraph._p.append(fld)


# ------------------------------------------------------------------ rendering state
@dataclass
class RenderStats:
    equations: int = 0
    failed: list[dict] = field(default_factory=list)


@dataclass
class _Ctx:
    doc: Document
    stats: RenderStats
    question_no: int | None = None


def _add_text(ctx: _Ctx, paragraph, text: str, bold: bool = False, size: float | None = None):
    """Add mixed Hebrew + $math$ text to a paragraph."""
    pos = 0
    for m in _MATH.finditer(text):
        if m.start() > pos:
            _plain(paragraph, text[pos:m.start()], bold, size)
        latex = m.group(1) if m.group(1) is not None else m.group(2)
        _add_math(ctx, paragraph, latex, display=m.group(1) is not None)
        pos = m.end()
    if pos < len(text):
        _plain(paragraph, text[pos:], bold, size)


def _plain(paragraph, s: str, bold: bool, size: float | None):
    s = s.replace("\\$", "$")
    if s:
        _set_rtl_run(paragraph.add_run(s), bold=bold, size=size)


def _add_math(ctx: _Ctx, paragraph, latex: str, display: bool):
    ctx.stats.equations += 1
    try:
        omml = copy.deepcopy(latex_to_omml(latex))
    except Exception as e:  # noqa: BLE001 - every failure falls back to visible LaTeX
        ctx.stats.failed.append({"question": ctx.question_no, "latex": latex[:160],
                                 "error": f"{type(e).__name__}: {e}"[:160]})
        run = paragraph.add_run(latex.strip())
        _set_rtl_run(run, rtl=False)
        return
    if display:
        para = etree.SubElement(paragraph._p, f"{{{MATH_NS}}}oMathPara")
        para.append(omml)
    else:
        paragraph._p.append(omml)


def _sub_indent(line: str) -> float:
    m = _SUB.match(line)
    if not m:
        return 0.0
    return 1.2 if (m.group("num") or m.group("pheb")) else 0.5


def _sub_label(line: str) -> str | None:
    m = _SUB.match(line)
    if not m:
        return None
    return m.group("heb") or m.group("num") or m.group("dot") or m.group("pheb")


def _split_table_row(line: str) -> list[str]:
    s = line.strip().removeprefix("|").removesuffix("|")
    return [c.strip() for c in s.split("|")]


def _add_table(ctx: _Ctx, rows: list[list[str]]):
    """A Markdown table as an RTL Word table: the first column is on the right."""
    ncols = max(len(r) for r in rows)
    table = ctx.doc.add_table(rows=len(rows), cols=ncols)
    table.style = "Table Grid"
    tblpr = table._tbl.tblPr
    style_el = tblpr.find(qn("w:tblStyle"))
    if style_el is not None:  # schema order: tblStyle, tblpPr, tblOverlap, bidiVisual, ...
        style_el.addnext(OxmlElement("w:bidiVisual"))
    else:
        tblpr.insert(0, OxmlElement("w:bidiVisual"))
    for i, row in enumerate(rows):
        for j in range(ncols):
            cell = table.cell(i, j)
            p = _bidi(cell.paragraphs[0], center=True, space_after_pt=0)
            _add_text(ctx, p, row[j] if j < len(row) else "", bold=(i == 0))
    spacer = _bidi(ctx.doc.add_paragraph(), space_after_pt=0)
    spacer.paragraph_format.space_before = Pt(0)


def render_text(ctx: _Ctx, text: str, sub_points: dict[str, int] | None = None, before_first_sub=None):
    """Render stored exercise text: lines, sub-questions, display math and tables.

    before_first_sub: called once, just before the first sub-question line (or at the end if there is none);
    used to place diagrams after the question stem.
    """
    lines = text.replace("\r\n", "\n").split("\n")
    i = 0
    used_labels: set[str] = set()
    while i < len(lines):
        line = lines[i]
        if not line.strip():
            i += 1
            continue
        if before_first_sub and _sub_label(line):
            before_first_sub()
            before_first_sub = None
        # Markdown table: a row line followed by a separator line
        if "|" in line and i + 1 < len(lines) and _TABLE_SEP.match(lines[i + 1]):
            rows = [_split_table_row(line)]
            i += 2
            while i < len(lines) and lines[i].strip().startswith("|"):
                rows.append(_split_table_row(lines[i]))
                i += 1
            _add_table(ctx, rows)
            continue
        p = _bidi(ctx.doc.add_paragraph(), indent_cm=_sub_indent(line), space_after_pt=4)
        _add_text(ctx, p, line.strip())
        label = _sub_label(line)
        # Points go on the first occurrence of a top-level Hebrew marker.
        if sub_points and label and label in sub_points and label not in used_labels:
            used_labels.add(label)
            _plain(p, f" ({sub_points[label]} נק')", bold=False, size=None)
        i += 1
    if before_first_sub:
        before_first_sub()


def _add_picture(ctx: _Ctx, path: str, width_px: int | None, height_px: int | None):
    p = _bidi(ctx.doc.add_paragraph(), center=True, space_after_pt=6)
    run = p.add_run()
    # Keep the original pixels; display at 120 px per inch, capped to the text block.
    max_w, max_h = Cm(15.0), Cm(11.0)
    if width_px and height_px:
        w, h = Emu(int(width_px / 120 * 914400)), Emu(int(height_px / 120 * 914400))
        scale = min(1.0, max_w / w, max_h / h)
        run.add_picture(path, width=Emu(int(w * scale)), height=Emu(int(h * scale)))
    else:
        run.add_picture(path, width=Cm(10))


# ------------------------------------------------------------------ document skeleton
def _new_document() -> Document:
    doc = Document()
    sec = doc.sections[0]
    sec.page_height, sec.page_width = Cm(29.7), Cm(21.0)
    sec.top_margin = sec.bottom_margin = Cm(2.0)
    sec.left_margin = sec.right_margin = Cm(2.0)
    # Section right-to-left (column order, page number side)
    grid = sec._sectPr.find(qn("w:docGrid"))
    if grid is not None:
        grid.addprevious(OxmlElement("w:bidi"))
    else:
        sec._sectPr.append(OxmlElement("w:bidi"))

    normal = doc.styles["Normal"]
    normal.font.name = FONT
    normal.font.size = Pt(BODY_PT)
    rpr = normal.element.get_or_add_rPr()
    fonts = rpr.find(qn("w:rFonts"))
    for attr in ("w:ascii", "w:hAnsi", "w:cs", "w:eastAsia"):
        fonts.set(qn(attr), FONT)
    szcs = OxmlElement("w:szCs")
    szcs.set(qn("w:val"), str(BODY_PT * 2))
    rpr.append(szcs)
    lang = OxmlElement("w:lang")
    lang.set(qn("w:val"), "he-IL")
    lang.set(qn("w:bidi"), "he-IL")
    rpr.append(lang)
    ppr = normal.element.get_or_add_pPr()
    ppr.append(OxmlElement("w:bidi"))

    # Footer: עמוד X מתוך Y
    footer_p = _bidi(sec.footer.paragraphs[0], center=True)
    _plain(footer_p, "עמוד ", False, 10)
    _field(footer_p, "PAGE")
    _plain(footer_p, " מתוך ", False, 10)
    _field(footer_p, "NUMPAGES")
    return doc


def _add_header(ctx: _Ctx, header: dict):
    doc = ctx.doc
    if header.get("school"):
        _add_text(ctx, _bidi(doc.add_paragraph(), center=True, space_after_pt=2), header["school"], size=13)
    title = header.get("title") or "מבחן במתמטיקה"
    _add_text(ctx, _bidi(doc.add_paragraph(), center=True, space_after_pt=4), title, bold=True, size=18)

    details = [(k, header.get(key)) for k, key in (("כיתה", "grade"), ("תאריך", "date"),
                                                   ("משך הבחינה", "duration"))]
    details = [f"{k}: {v}" for k, v in details if v]
    if details:
        _add_text(ctx, _bidi(doc.add_paragraph(), center=True, space_after_pt=8), "     ".join(details), size=12)

    _add_text(ctx, _bidi(doc.add_paragraph(), space_after_pt=8),
              "שם התלמיד/ה: ____________________     כיתה: ________", size=12)

    instructions = header.get("instructions")
    if instructions:
        if isinstance(instructions, str):
            instructions = [s for s in instructions.split("\n") if s.strip()]
        _add_text(ctx, _bidi(doc.add_paragraph(), space_after_pt=2), "הוראות:", bold=True)
        for line in instructions:
            _add_text(ctx, _bidi(doc.add_paragraph(), indent_cm=0.5, space_after_pt=2), f"• {line.strip()}")
    _bidi(doc.add_paragraph(), space_after_pt=4)


def _question_heading(ctx: _Ctx, n: int, points: int | None):
    head = f"שאלה {n}" + (f" ({points} נקודות)" if points else "")
    p = _bidi(ctx.doc.add_paragraph(), keep_next=True, space_after_pt=4)
    p.paragraph_format.space_before = Pt(10)
    _add_text(ctx, p, head, bold=True, size=13)


# ------------------------------------------------------------------ public API
def build_exam_docx(questions: list[dict], header: dict, output_path: str | Path, answer_key: bool = False,
                    one_per_page: bool = False, answer_key_form: str = "both") -> RenderStats:
    """Write one exam file.

    questions: ordered dicts with hebrew_latex_text, points (int|None), sub_points ({label: pts}|None),
      diagrams ([{file_path, width_px, height_px}]), solution_short, solution_text (long), id.
    header: title, school, grade, date, duration, instructions (str with newlines or list), closing.
    answer_key: write the solutions file instead (question text is not repeated).
    answer_key_form: both (final answer, then the full solution) | short (final values) | long (full solution).
    """
    stats = RenderStats()
    doc = _new_document()
    ctx = _Ctx(doc=doc, stats=stats)
    if answer_key:
        h = dict(header)
        h["title"] = f"{header.get('title') or 'מבחן במתמטיקה'} – פתרונות"
        h.pop("instructions", None)
        _add_text(ctx, _bidi(doc.add_paragraph(), center=True, space_after_pt=8), h["title"], bold=True, size=18)
    else:
        _add_header(ctx, header)

    for n, q in enumerate(questions, 1):
        ctx.question_no = n
        if one_per_page and n > 1 and not answer_key:
            doc.add_paragraph().add_run().add_break(WD_BREAK.PAGE)
        _question_heading(ctx, n, q.get("points"))
        if answer_key:
            short = (q.get("solution_short") or "").strip() if answer_key_form in ("both", "short") else ""
            long_ = (q.get("solution_text") or "").strip() if answer_key_form in ("both", "long") else ""
            if not short and not long_:  # fall back to whichever form exists
                short = (q.get("solution_short") or "").strip()
                long_ = "" if short else (q.get("solution_text") or "").strip()
            if short and long_:
                _add_text(ctx, _bidi(doc.add_paragraph()), "תשובה סופית:", bold=True)
                render_text(ctx, short)
                _add_text(ctx, _bidi(doc.add_paragraph()), "פתרון מלא:", bold=True)
                render_text(ctx, long_)
            else:
                render_text(ctx, short or long_ or "(אין פתרון במאגר לשאלה זו)")
            continue
        def diagrams(q=q):
            for d in q.get("diagrams") or []:
                _add_picture(ctx, d["file_path"], d.get("width_px"), d.get("height_px"))

        render_text(ctx, q["hebrew_latex_text"], q.get("sub_points"), before_first_sub=diagrams)

    if not answer_key:
        closing = header.get("closing", "בהצלחה!")
        if closing:
            p = _bidi(doc.add_paragraph(), center=True)
            p.paragraph_format.space_before = Pt(18)
            _add_text(ctx, p, closing, bold=True, size=14)

    output_path = Path(output_path)
    output_path.parent.mkdir(parents=True, exist_ok=True)
    doc.save(str(output_path))
    return stats


__all__ = ["RenderStats", "build_exam_docx", "latex_to_omml", "render_text"]
