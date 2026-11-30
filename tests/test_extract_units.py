"""Unit tests for extraction helpers (no LLM calls)."""

import pytest
from PIL import Image

from mathexam.extract import docx_native, images, latex, normalize
from mathexam.extract.fixups import fix_latex_escapes


@pytest.mark.parametrize("broken, fixed", [
    ("ההסתברות היא $\x0crac{1}{3}$", "ההסתברות היא $\\frac{1}{3}$"),           # \f -> form feed
    ("$\triangle ABC$", "$\\triangle ABC$"),                                       # \t -> tab, inside math
    ("$a \times b$ ו-$\x08egin{cases}x\\end{cases}$", "$a \\times b$ ו-$\\begin{cases}x\\end{cases}$"),
    ("$x \neq 2$", "$x \\neq 2$"),                                                 # \n -> newline, inside math
    ("שורה ראשונה\nשורה שנייה", "שורה ראשונה\nשורה שנייה"),                       # real newline in prose stays
])
def test_fix_latex_escapes(broken, fixed):
    assert fix_latex_escapes(broken) == fixed


def test_validate_latex():
    ok = latex.validate("פתרו: $x^2-5x+6=0$ ו-$\\frac{1}{2}$")
    assert ok["ok"] and ok["segments"] == 2
    bad = latex.validate("$\\frac{1}{2$ וגם $ לבד")
    assert not bad["ok"] and bad["invalid"]


def test_plain_text_drops_math():
    assert latex.plain_text("פתרו את $x^2=4$ **מיד**") == "פתרו את מיד"


def test_garble_score_detects_pdf_conversion_artifacts():
    clean, _ = docx_native.garble("שני אנשים יורים למטרה (ראו שרטוט).\n\nא. מהי ההסתברות?")
    dirty, detail = docx_native.garble("קולעים לאזור זה )ראו סרטוט(.\n. איזה מבין הגרפים\n.^1^ ~3~")
    assert clean == 0 and dirty > docx_native.GARBLE_THRESHOLD
    assert detail["reversed_parens"] == 1 and detail["broken_fractions"] == 2 and detail["lost_markers"] == 1


def test_chunks_respect_size_and_keep_image_ids():
    md = "\n\n".join(f"פסקה {i} " + "א" * 3000 + f" [IMG {i}]" for i in range(1, 11))
    doc = docx_native.NativeDoc(md, {}, 0.0, {}, 0)
    parts = docx_native.chunks(doc)
    assert len(parts) > 1 and all(len(c.text) <= docx_native.CHUNK_CHARS + 3100 for c in parts)
    assert sorted(i for c in parts for i in c.image_ids) == list(range(1, 11))


def test_normalize_resolve_prefers_exercise_code_and_questionnaire_level():
    ref = {"35381": {"level": "U3", "verified": False}, "35183": {"level": "U4", "verified": True}}
    fields, reasons = normalize.resolve(
        {"bagrut_code": "שאלון 381", "level": "U4", "domain": "הסתברות", "grade": "11"},
        {"bagrut_code": "35371", "grade": 12}, ref)
    assert fields["bagrut_code"] == "35381" and fields["level"] == "U3"   # the questionnaire decides the level
    assert fields["domain"] == "PROB" and fields["grade"] == 11
    assert any("conflicts" in r for r in reasons)
    _, reasons2 = normalize.resolve({"bagrut_code": "173", "domain": "XYZ"}, {}, ref)
    assert any("unknown questionnaire" in r for r in reasons2) and any("domain" in r for r in reasons2)


def _item(no, text, part, ref=None, cont=False):
    from mathexam.extract.run import Item
    from mathexam.extract.schema import Exercise
    return Item(Exercise(source_question_no=no, text=text, source_ref=ref, continues_previous=cont), parts=[part])


def test_merge_same_question_split_across_page_batches():
    from mathexam.extract.run import _merge_continuations
    items = [_item("1", "א. חלק ראשון", "pages 1-3"), _item("1", "ב. המשך", "pages 4-6"),
             _item("2", "שאלה אחרת", "pages 4-6"), _item(None, "ג. המשך 2", "pages 7-9", cont=True)]
    merged = _merge_continuations(items)
    assert [m.ex.source_question_no for m in merged] == ["1", "2"]
    assert "ב. המשך" in merged[0].ex.text and "ג. המשך 2" in merged[1].ex.text


def test_merge_keeps_same_number_within_one_batch():
    from mathexam.extract.run import _merge_continuations
    items = [_item("1", "שאלה 1 מאוסף א", "chunk 1"), _item("1", "שאלה 1 מאוסף ב", "chunk 1")]
    assert len(_merge_continuations(items)) == 2  # collections restart numbering per section


def test_harmonize_source_refs_uses_the_year_hint():
    from mathexam.extract.run import _harmonize_source_refs
    good, bad = 'מתמטיקה, חורף תשפ"ו, מס\' 35371', 'מתמטיקה, חורף תשפ"ג, מס\' 35371'
    items = [_item("1", "x", "p1", good), _item("2", "y", "p1", good),
             _item("3", "z", "p4", bad), _item("4", "w", "p4", bad), _item("5", "v", "p4", bad)]
    hints = {"source_type": "BAGRUT", "school_year": "2025-2026"}
    assert _harmonize_source_refs(items, hints) == 3            # the majority is wrong; the hint decides
    assert {i.ex.source_ref for i in items} == {good} and "corrected" in items[2].ex.notes
    collection = [_item("1", "x", "p1", good), _item("2", "y", "p1", bad)]
    assert _harmonize_source_refs(collection, {"source_type": "COLLECTION"}) == 0


def test_crop_with_bbox_and_bad_bbox(tmp_path):
    src = tmp_path / "page.png"
    Image.new("RGB", (1000, 2000), "white").save(src)
    w, h = images.crop(src, [100, 200, 300, 600], tmp_path / "c.png", pad=0)
    assert (w, h) == (400, 400)
    assert not images.valid_bbox([300, 200, 100, 600]) and not images.valid_bbox([0, 0, 1001, 5])
