"""Unit tests for skip rules and path hints, using real NAS/Drive name patterns."""

import pytest

from mathexam.ingest.hints import normalize_bagrut, parse_hints
from mathexam.ingest.models import DiscoveredFile
from mathexam.ingest.rules import skip_reason, word_stems


def df(rel_path: str, stems=frozenset()) -> DiscoveredFile:
    name = rel_path.rsplit("/", 1)[-1]
    ext = "." + name.rsplit(".", 1)[-1].lower() if "." in name else ""
    return DiscoveredFile("nas", "x", rel_path, name, ext, sibling_word_stems=stems)


@pytest.mark.parametrize("rel_path, expected", [
    ("371/מתכונת 1 - שאלון 371.docx", None),
    ("mivhanim_2024-2025/תשפה - עבודה להגשה משפרי ציון 183 רוסית.docx", "language"),
    ("801/Контрольная.docx", "language"),
    ("Nushaot/דף נוסחאות 371.pdf", "excluded"),
    ("371/Thumbs.db", "system"),
    ("371/~$מתכונת.docx", "system"),
    ("371/אוסף מצגות.pptx", "unsupported"),
    ("371/scan.jpg", None),
    ("371/old.doc", None),
])
def test_skip_reason(rel_path, expected):
    assert skip_reason(df(rel_path)) == expected


def test_pdf_twin_of_word_file_is_skipped():
    stems = word_stems(["statistika_371.docx", "statistika_371.pdf", "other.pdf"])
    assert skip_reason(df("statistika_371.pdf", stems)) == "twin"
    assert skip_reason(df("other.pdf", stems)) is None


@pytest.mark.parametrize("token, code", [
    ("371", "35371"), ("183", "35183"), ("035381", "35381"), ("35582", "35582"),
    ("801", "801"), ("999", None), ("2024", None), ("100", None),
])
def test_normalize_bagrut(token, code):
    assert normalize_bagrut(token) == code


def test_hints_folder_code_and_mock():
    h = parse_hints("371/מתכונת 1 - שאלון 371 - אתי עוזרי ויצחק שלו.docx")
    assert h["bagrut_code"] == "35371" and h["source_type"] == "MOCK"


def test_hints_level_and_grade_and_hebrew_year():
    h = parse_hints("משאבי הוראה ליא 3 יחל  תשפה 19.8.24 .docx.docx")
    assert h["level"] == "U3" and h["grade"] == 11
    assert h["school_year"] == "2024-2025" and h["source_type"] == "TEACHING"
    assert "bagrut_code" not in h  # the date 19.8.24 isn't a code


def test_hints_183_is_level_u4_from_name():
    h = parse_hints("mivhanim_2024-2025/תשפה - עבודה להגשה שאלון 183 (תלמידי 4 יחל).docx")
    assert h["bagrut_code"] == "35183" and h["level"] == "U4"
    assert h["school_year"] == "2024-2025" and h["source_type"] == "WORKSHEET"


def test_hints_file_code_overrides_folder_but_both_kept():
    h = parse_hints("371/אוסף שאלות אוריינות (סדרה חשבונית+טריגו מישור) 381 החדש.pdf")
    assert h["bagrut_code"] == "35381"
    assert h["bagrut_candidates"] == ["35371", "35381"]
    assert h["source_type"] == "COLLECTION"


def test_hints_grade_12_and_bagrut_winter():
    h = parse_hints("final/מועד חורף תשפו 2026.pdf")
    assert h["source_type"] == "BAGRUT" and h["school_year"] == "2025-2026"
    h2 = parse_hints("תכנון לינארי יב 3 יחל- חלק ב- שם המורה")
    assert h2["grade"] == 12 and h2["level"] == "U3"


def test_hints_collection_of_bagrut_questions_is_collection():
    assert parse_hints("אוסף שאלות בגרות ראייה מרחבית")["source_type"] == "COLLECTION"


def test_hints_common_word_is_not_a_grade():
    assert "grade" not in parse_hints("היא פתרה את המשוואה.docx")  # "היא" isn't grade 11
