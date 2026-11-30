"""Phase 5: RTL Word exam compiler."""

import uuid
import zipfile
from pathlib import Path

import pytest
from lxml import etree
from PIL import Image

from mathexam import exam_compiler
from mathexam.bank import upsert_exercise
from mathexam.db import connect
from mathexam.docx_builder import build_exam_docx, latex_to_omml

W = "http://schemas.openxmlformats.org/wordprocessingml/2006/main"
M = "http://schemas.openxmlformats.org/officeDocument/2006/math"
NS = {"w": W, "m": M}

TEXT = ("נתונה הפונקציה $f(x)=\\frac{x^2-4}{x+1}$ בתחום $x \\ne -1$.\n"
        "| $x$ | $0$ | $1$ |\n|---|---|---|\n| $f(x)$ | $-4$ | $-1.5$ |\n"
        "א. מצאו את נקודות החיתוך עם הצירים.\n"
        "ב. (1) מצאו את $f'(x)$.\n"
        "(2) המחיר הוא $5\\$$ לכל יחידה.\n"
        "ג. שבור: $\\frac{1}{2$ כאן.")


def _xml(path: Path, part: str = "word/document.xml") -> etree._Element:
    return etree.fromstring(zipfile.ZipFile(path).read(part))


def _png(path: Path) -> str:
    Image.new("RGB", (240, 120), "white").save(path)
    return str(path)


def test_latex_to_omml():
    el = latex_to_omml("\\frac{a}{b}+\\sqrt{x}")
    assert el.tag == f"{{{M}}}oMath"
    assert el.find(".//m:f", NS) is not None and el.find(".//m:rad", NS) is not None
    with pytest.raises(ValueError):
        latex_to_omml("\\frac{1}{2")


def test_build_rtl_document(tmp_path):
    out = tmp_path / "e.docx"
    q = {"id": 1, "hebrew_latex_text": TEXT, "points": 30, "sub_points": {"א": 10, "ב": 12, "ג": 8},
         "diagrams": [{"file_path": _png(tmp_path / "d.png"), "width_px": 240, "height_px": 120}]}
    stats = build_exam_docx([q], {"title": "מבחן", "instructions": "ענו על הכל"}, out)
    assert stats.failed and stats.failed[0]["latex"].startswith("\\frac{1}{2")
    assert stats.equations == 11 and len(stats.failed) == 1

    doc = _xml(out)
    body = doc.find("w:body", NS)
    paras = body.findall("w:p", NS)
    assert all(p.find("w:pPr/w:bidi", NS) is not None for p in paras)
    assert doc.find(".//w:sectPr/w:bidi", NS) is not None
    assert len(doc.findall(".//m:oMath", NS)) == 10
    assert doc.find(".//w:tbl/w:tblPr/w:bidiVisual", NS) is not None
    text = "".join(doc.itertext())
    assert "שאלה 1 (30 נקודות)" in text and "(10 נק')" in text and "(12 נק')" in text
    wt = "".join(t.text or "" for t in doc.iter(f"{{{W}}}t"))
    assert "$" not in wt and "5$" in "".join(t.text or "" for t in doc.iter(f"{{{M}}}t"))  # \$ is in the math
    assert "\\frac{1}{2" in text  # failed equation shown as LaTeX
    # the diagram comes after the stem and the table, before sub-question א
    order = [("pic" if p.find(".//w:drawing", NS) is not None else "".join(p.itertext())) for p in paras]
    pic = order.index("pic")
    assert "נתונה הפונקציה" in "".join(order[:pic]) and order[pic + 1].startswith("א.")
    # sub-questions are indented from the right; nested (1)/(2) further
    ind = {("".join(p.itertext()))[:3]: p.find("w:pPr/w:ind", NS) for p in paras}
    assert int(ind["(2)"].get(f"{{{W}}}left")) > int(ind["א. "].get(f"{{{W}}}left"))
    footer = "".join(_xml(out, "word/footer1.xml").itertext()) if "word/footer1.xml" in \
        zipfile.ZipFile(out).namelist() else ""
    assert "עמוד" in footer


def test_run_properties_in_schema_order(tmp_path):
    """Word refuses files whose rPr children are out of order."""
    out = tmp_path / "o.docx"
    build_exam_docx([{"id": 1, "hebrew_latex_text": "א. $x$", "points": 5}], {"title": "ת"}, out)
    order = ["rStyle", "rFonts", "b", "bCs", "i", "iCs", "sz", "szCs", "rtl", "lang"]
    for rpr in _xml(out).iter(f"{{{W}}}rPr"):
        tags = [etree.QName(c).localname for c in rpr if etree.QName(c).namespace == W]
        known = [t for t in tags if t in order]
        assert known == sorted(known, key=order.index), tags


def test_answer_key(tmp_path):
    out = tmp_path / "k.docx"
    build_exam_docx([{"id": 1, "hebrew_latex_text": "שאלה", "solution_text": "$x=2$"},
                     {"id": 2, "hebrew_latex_text": "שאלה"}], {"title": "מבחן"}, out, answer_key=True)
    text = "".join(_xml(out).itertext())
    assert "פתרונות" in text and "אין פתרון" in text


# ------------------------------------------------------------------ DB-backed compile
@pytest.fixture
def exercises():
    sha = uuid.uuid4().hex + uuid.uuid4().hex
    with connect() as conn:
        fid = conn.execute("INSERT INTO source_files (sha256, file_name, file_ext, status, hints)"
                           " VALUES (%s, 'phase5-test.docx', '.docx', 'extracted', '{}') RETURNING id",
                           (sha,)).fetchone()["id"]
        conn.commit()
    ids = [upsert_exercise(source_file_id=fid, hebrew_latex_text=f"שאלה {n}: פתרו $x+{n}=0$.", domain="ALG",
                           solution_text=f"$x=-{n}$")["id"] for n in range(1, 4)]
    yield ids
    with connect() as conn:
        rows = conn.execute("SELECT options FROM exports WHERE exercise_ids && %s::bigint[]", (ids,)).fetchall()
        for r in rows:
            for f in r["options"].get("files", []):
                Path(f).unlink(missing_ok=True)
        conn.execute("DELETE FROM exports WHERE exercise_ids && %s::bigint[]", (ids,))
        conn.execute("DELETE FROM source_files WHERE id = %s", (fid,))
        conn.commit()


def test_compile_exam(exercises):
    ids = exercises
    with pytest.raises(exam_compiler.CompileError, match="not approved"):
        exam_compiler.compile_exam(ids)
    name = f"pytest_{uuid.uuid4().hex[:8]}.docx"
    hdr = {"title": "בדיקה", "points_per_question": {str(i): 30 for i in ids}}
    r = exam_compiler.compile_exam(ids, hdr, name, {"allow_unapproved": True, "answer_key": True,
                                                    "version_b": True})
    kinds = {f["kind"]: f for f in r["files"]}
    assert set(kinds) == {"exam", "answers", "version_b", "version_b_answers"}
    assert kinds["version_b"]["order"] != ids and sorted(kinds["version_b"]["order"]) == sorted(ids)
    assert r["failed_equations"] == 0 and r["total_points"] == 90
    assert any("not 100" in w for w in r["warnings"]) and any("draft" in w for w in r["warnings"])
    assert all(Path(f["path"]).exists() for f in r["files"])
    # never overwrite
    r2 = exam_compiler.compile_exam(ids, None, name, {"allow_unapproved": True})
    assert r2["output_path"] != r["output_path"] and r2["output_path"].endswith("_2.docx")
    with pytest.raises(exam_compiler.CompileError, match="under"):
        exam_compiler.compile_exam(ids, None, "/tmp/x.docx", {"allow_unapproved": True})
    with pytest.raises(exam_compiler.CompileError, match="not in the exam"):
        exam_compiler.compile_exam(ids, {"points_per_question": {"999999999": 5}}, None, {"allow_unapproved": True})
