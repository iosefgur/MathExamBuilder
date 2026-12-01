"""Exam dates from Hebrew text, folder keywords, and the image-anchor fix for Word files."""

import pytest

from mathexam.extract import docx_native
from mathexam.extract.run import Item, _shared_images
from mathexam.extract.schema import DiagramRef, Exercise
from mathexam.ingest.exam_date import date_keywords, parse_exam_date
from mathexam.ingest.hints import parse_hints
from mathexam.ingest.models import DiscoveredFile
from mathexam.ingest.rules import skip_reason


@pytest.mark.parametrize("text, season, year, moed", [
    ('מועד\tהבחינה:\tקיץ\tתשפ"ג,\t\n2023', "קיץ", 2023, None),
    ("בגרות חורף תשפג 2023", "חורף", 2023, None),
    ("בגרות חורף  (אפריל) תשפא 2021", "חורף", 2021, None),
    ("שאלון 371: מועד א' (מיוחד) קיץ תשפ\"א 2021", "קיץ", 2021, "א"),
    ("שאלון 172: מועד ב' קיץ תשפ\"ב", "קיץ", 2022, "ב"),
    ('בגרות קיץ תש"פ', "קיץ", 2020, None),
    ("בגרות חורף נבצרים תשפב 2022 ", "חורף", 2022, "נבצרים"),
])
def test_parse_exam_date(text, season, year, moed):
    d = parse_exam_date(text)
    assert d and d["season"] == season and d["year"] == year and d["moed"] == moed


@pytest.mark.parametrize("text", [
    "בגרויות 371 עד תשפו חורף",          # a range, not a date
    "דף עבודה 2 - דיאגרמת מקלות",
    "תשובות: א. 14 ב. יוגורט",
])
def test_parse_exam_date_rejects(text):
    assert parse_exam_date(text) is None


def test_date_keywords():
    d = parse_exam_date('מועד הבחינה: קיץ תשפ"ג, 2023')
    assert date_keywords(d) == ["קיץ 2023", 'קיץ תשפ"ג', "2023", 'תשפ"ג']


def test_hints_folder_keywords_and_file_date():
    h = parse_hints("שאלון 173/בגרויות 172/בגרויות 172/בגרות קיץ תשפג 2023.pdf")
    assert h["keywords"] == ["שאלון 173", "בגרויות 172"]
    assert h["exam_date"]["season"] == "קיץ" and h["exam_date"]["year"] == 2023
    assert h["bagrut_code"] == "35172"
    assert "exam_date" not in parse_hints("שאלון 173/סטטיסטיקה/דף עבודה 1.docx")


def test_old_library_is_never_ingested():
    df = DiscoveredFile("local", "x", "old_library/statistika_371.docx", "statistika_371.docx", ".docx")
    assert skip_reason(df) == "excluded"


def test_images_before_a_question_number_move_to_that_question():
    md = ("תשובות: (א) 85\n\n [IMG 9] **17.** ***שאלון 371: מועד קיץ***\n\n"
          ">  [IMG 13] **20. *שאלון 172:*** ***מועד א***\n\n [IMG 16] בדיאגרמת העיגול")
    out = docx_native.attach_leading_images(md)
    assert " **17.** ***שאלון 371: מועד קיץ*** [IMG 9]" in out
    assert ">  **20. *שאלון 172:*** ***מועד א*** [IMG 13]" in out
    assert " [IMG 16] בדיאגרמת העיגול" in out      # not a question number: unchanged
    assert "(א) 85\n" in out


def test_shared_image_is_flagged():
    a = Item(Exercise(source_question_no="16", text="x", diagrams=[DiagramRef(image_id=9)]))
    b = Item(Exercise(source_question_no="17", text="y", diagrams=[DiagramRef(image_id=9)]))
    c = Item(Exercise(source_question_no="18", text="z", diagrams=[DiagramRef(image_id=10)]))
    notes = _shared_images([a, b, c])
    assert set(notes) == {0, 1} and "16, 17" in notes[0][0]


@pytest.mark.parametrize("text, season, year, moed", [
    ("מועד חורף תשפו 2026", "חורף", 2026, None),          # "מועד" ends with "עד": not a range
    ("מועד א תשפא 2021", "קיץ", 2021, "א"),               # מועד א/ב without a season = summer session
    ("מועד מיוחד יוני תשפא 2021", "קיץ", 2021, "מיוחד"),
    ("מועד קיץ מיוחד תשפג 2023", "קיץ", 2023, "מיוחד"),
])
def test_parse_exam_date_without_season_word(text, season, year, moed):
    d = parse_exam_date(text)
    assert d and (d["season"], d["year"], d["moed"]) == (season, year, moed)
