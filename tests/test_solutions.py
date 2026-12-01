"""Solution files: linking to their exam, attaching short/long solutions, collection priority, answer key."""

import uuid
import zipfile

import pytest
from psycopg.types.json import Jsonb

from mathexam.bank import upsert_exercise
from mathexam.db import connect
from mathexam.docx_builder import build_exam_docx
from mathexam.extract.schema import Answer
from mathexam.extract.solutions import (NO_MATCH, _merge, attach_solutions, is_solution_name, link_solution_files,
                                        reapply_cached)
from mathexam.ingest.hints import parse_hints
from mathexam.ingest.priority import COLLECTION_PRIORITY, default_priority


@pytest.mark.parametrize("rel_path, last", [
    ("שאלון 371/בגרויות 371/חוברת בגרויות 371 יואל גבע.pdf", True),
    ("שאלון 372/בגרויות 372/אוסף שאלות בגרות 372.pdf", True),
    ("שאלון 371/בגרויות 371/בגרויות 371 עד תשפו חורף.pdf", True),
    ("שאלון 173/בגרויות 172/בגרויות 172/בגרויות 172 2022-2024.pdf", True),
    ("שאלון 372/התפלגות נורמלית/התפלגות נורמלית - חוברת עבודה.docx", False),
    ("שאלון 371/בגרויות 371/מועד א קיץ תשפג 2023.pdf", False),
])
def test_large_collections_go_last(rel_path, last):
    assert (default_priority(rel_path) == COLLECTION_PRIORITY) is last


def test_solution_names():
    assert is_solution_name("מועד ב קיץ 2026 פתרון.pdf") and is_solution_name("מועד א תשפו 2026 פתרונות.pdf")
    assert not is_solution_name("מועד א קיץ תשפו 2026.pdf")


def test_merge_joins_parts_of_one_solution():
    out = _merge([Answer(question_no="1", short="א. 3", long="שלב 1"), Answer(question_no="1.", long="שלב 2"),
                  Answer(question_no="2", short="ב. 5")])
    assert [o["question_no"] for o in out] == ["1", "2"]
    assert out[0]["long"] == "שלב 1\nשלב 2" and out[0]["short"] == "א. 3"


@pytest.fixture
def exam_and_solution():
    folder = f"שאלון 371/בגרויות 371 {uuid.uuid4().hex[:6]}"
    ids = {}
    with connect() as conn:
        for key, name in (("exam", "מועד ב קיץ תשפו 2026.pdf"), ("sol", "מועד ב קיץ תשפה 2026 פתרון .pdf"),
                          ("orphan", "פתרון מועד ג קיץ תשפו 2026.pdf")):
            rel = f"{folder}/{name}"
            ids[key] = conn.execute(
                "INSERT INTO source_files (sha256, file_name, file_ext, status, hints, staged_path)"
                " VALUES (%s, %s, '.pdf', %s, %s, '/x.pdf') RETURNING id",
                (uuid.uuid4().hex * 2, name, "extracted" if key == "exam" else "staged",
                 Jsonb(parse_hints(rel)))).fetchone()["id"]
            conn.execute("INSERT INTO source_file_locations (source_file_id, source_kind, source_uri, rel_path)"
                         " VALUES (%s, 'local', %s, %s)", (ids[key], f"test://{rel}", rel))
        conn.commit()
    ex = {q: upsert_exercise(source_file_id=ids["exam"], hebrew_latex_text=f"שאלה {q}: $x+{q}=7$",
                             source_question_no=q, domain="ALG")["id"] for q in ("1", "2")}
    yield ids, ex
    with connect() as conn:
        conn.execute("DELETE FROM source_files WHERE id = ANY(%s)", (list(ids.values()),))
        conn.commit()


def test_link_attach_and_reapply(exam_and_solution):
    ids, ex = exam_and_solution
    with connect() as conn:
        link_solution_files(conn)
        rows = {r["id"]: r for r in conn.execute("SELECT id, status, solution_for, skip_reason FROM source_files"
                                                  " WHERE id = ANY(%s)", (list(ids.values()),))}
        assert rows[ids["sol"]]["solution_for"] == ids["exam"]          # 'תשפה 2026' in the name: 2026 wins
        assert rows[ids["orphan"]]["status"] == "skipped_excluded" and rows[ids["orphan"]]["skip_reason"] == NO_MATCH

        conn.execute("UPDATE exercises SET solution_short = 'א. 9' WHERE id = %s", (ex["2"],))
        sols = [{"question_no": "1", "short": "$x=6$", "long": "מעבירים אגף: $x=7-1=6$"},
                {"question_no": "2", "short": "$x=5$", "long": "$x=7-2=5$"},
                {"question_no": "7", "short": "?", "long": None}]
        stats = attach_solutions(conn, ids["exam"], sols)
        assert stats["attached"] == 2 and stats["unmatched"] == ["7"]
        got = {r["id"]: r for r in conn.execute("SELECT id, solution_short, solution_text FROM exercises"
                                                 " WHERE id = ANY(%s)", (list(ex.values()),))}
        assert got[ex["1"]]["solution_short"] == "$x=6$" and "6" in got[ex["1"]]["solution_text"]
        assert got[ex["2"]]["solution_short"] == "א. 9"                  # never overwritten
        assert got[ex["2"]]["solution_text"] == "$x=7-2=5$"

        # re-extraction wipes the exercises; the cached solutions come back without the LLM
        conn.execute("UPDATE source_files SET solutions = %s WHERE id = %s", (Jsonb(sols), ids["sol"]))
        conn.execute("UPDATE exercises SET solution_short = NULL, solution_text = NULL WHERE source_file_id = %s",
                     (ids["exam"],))
        assert reapply_cached(conn, ids["exam"]) == 2
        conn.commit()


def test_answer_key_has_both_forms(tmp_path):
    q = {"id": 1, "hebrew_latex_text": "פתרו $x+1=7$", "points": 10, "solution_short": "$x=6$",
         "solution_text": "מחסרים 1: $x=7-1=6$"}
    for form, expect, absent in (("both", ["תשובה סופית", "פתרון מלא", "מחסרים"], []),
                                 ("short", [], ["מחסרים"]), ("long", ["מחסרים"], ["תשובה סופית"])):
        out = tmp_path / f"{form}.docx"
        build_exam_docx([q], {"title": "מבחן"}, out, answer_key=True, answer_key_form=form)
        xml = zipfile.ZipFile(out).read("word/document.xml").decode()
        assert all(e in xml for e in expect) and not any(a in xml for a in absent)
