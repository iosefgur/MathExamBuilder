"""Phase 6: hybrid exercise search."""

import uuid

import pytest

from mathexam import search
from mathexam.bank import upsert_exercise
from mathexam.db import connect
from mathexam.search import SearchError, build_filters, hybrid_exercise_search


def test_filters_normalize():
    where, _params, used = build_filters(grade="יב", level='3 יח"ל', domain=["תכנון לינארי", "SPACE"],
                                        difficulty=[1, "2"], has_diagram=True, status="any")
    assert used["grade"] == 12 and used["level"] == ["U3"] and used["domain"] == ["LP", "SPACE"]
    assert used["difficulty"] == [1, 2] and "e.diagram_count > 0" in where
    assert any("NOT IN ('duplicate', 'rejected')" in w for w in where)
    for bad in ({"grade": "יג"}, {"domain": "שירה"}, {"status": "all"}, {"source_type": "BOOK"}):
        with pytest.raises(SearchError):
            build_filters(**bad)


def test_rrf_rewards_agreement():
    fused = search._rrf({"a": [1, 2, 3], "b": [2, 1], "c": [2]})
    assert max(fused, key=lambda i: fused[i]["score"]) == 2
    assert fused[3]["matched_by"] == {"a": 3}


def test_snippet_skips_tables():
    s = search._snippet("נתונה טבלה:\n| א | ב |\n|---|---|\n| 1 | 2 |\nא. חשבו.")
    assert "|" not in s and "[טבלה]" in s and "חשבו" in s


@pytest.fixture
def bank():
    sha = uuid.uuid4().hex + uuid.uuid4().hex
    word = "זברוניםקסומים"  # a made-up word nothing else in the bank contains
    with connect() as conn:
        fid = conn.execute("INSERT INTO source_files (sha256, file_name, file_ext, status, hints)"
                           " VALUES (%s, 'phase6-test.docx', '.docx', 'extracted', '{}') RETURNING id",
                           (sha,)).fetchone()["id"]
        conn.commit()
    mk = lambda text, **kw: upsert_exercise(source_file_id=fid, hebrew_latex_text=text,
                                            **{"domain": "ALG", "grade": 9, **kw})["id"]
    ids = {
        "hit": mk(f"בגן יש {word} רבים. א. כמה {word} יש אם $x+3=7$?", topics=[word]),
        "dup": mk(f"בגן יש {word} רבים מאוד. א. כמה {word} יש אם $x+3=7$?"),
        "other": mk("פתרו את המשוואה $2x-5=9$.", domain="ALG", difficulty=3),
    }
    with connect() as conn:
        conn.execute("UPDATE exercises SET near_duplicate_of = %s WHERE id = %s", (ids["hit"], ids["dup"]))
        conn.commit()
    yield word, ids
    with connect() as conn:
        conn.execute("DELETE FROM source_files WHERE id = %s", (fid,))
        conn.commit()


def test_search_ranks_and_collapses(bank):
    word, ids = bank
    r = hybrid_exercise_search(word, grade=9, domain="ALG", status="pending_review", limit=5)
    top = r["results"][0]
    assert top["id"] == ids["hit"] and {"fts", "topics"} <= set(top["matched_by"])
    assert ids["dup"] in top["near_duplicates_hidden"]
    assert ids["dup"] not in [x["id"] for x in r["results"]]
    assert r["filters"]["grade"] == 9 and not r["warnings"]
    # exclude_ids and difficulty filters
    r = hybrid_exercise_search(word, grade=9, status="pending_review", exclude_ids=[ids["hit"]], limit=50)
    assert ids["hit"] not in [x["id"] for x in r["results"]]
    r = hybrid_exercise_search("", grade=9, difficulty=3, status="pending_review", limit=50)
    assert ids["other"] in [x["id"] for x in r["results"]] and all(x["difficulty"] == 3 for x in r["results"])


def test_default_is_approved_only(bank):
    word, ids = bank
    r = hybrid_exercise_search(word, grade=9, limit=50)
    assert not {ids["hit"], ids["dup"], ids["other"]} & {x["id"] for x in r["results"]}


def test_keyword_year_and_season_filters(bank):
    word, ids = bank
    with connect() as conn:
        conn.execute("UPDATE exercises SET keywords = %s, exam_season = 'קיץ', exam_year = 2023 WHERE id = %s",
                     (["שאלון 173", "בגרויות 172", "קיץ 2023"], ids["other"]))
        conn.commit()
    got = lambda **kw: [x["id"] for x in hybrid_exercise_search("", status="pending_review", limit=50, **kw)["results"]]
    assert got(keywords="בגרויות 172") == [ids["other"]]
    assert got(keywords=["172"], exam_year=2023, exam_season="summer") == [ids["other"]]
    assert ids["other"] not in got(keywords="בגרויות 172", exam_year=2022)
    # a folder name in the query ranks by keyword like a topic tag
    r = hybrid_exercise_search("שאלון 173", status="pending_review", limit=5)
    assert r["results"][0]["id"] == ids["other"] and "topics" in r["results"][0]["matched_by"]
    assert r["results"][0]["keywords"][0] == "שאלון 173"
    with pytest.raises(SearchError):
        build_filters(exam_year="תשפג")
