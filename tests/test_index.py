"""Phase 3: tag normalization, vectors, near-duplicates and upsert_exercise_db."""

import uuid

import pytest
from PIL import Image

from mathexam import index
from mathexam.bank import UpsertError, upsert_exercise
from mathexam.db import connect
from mathexam.extract import normalize

REF = {"35371": {"level": "U3", "typical_grade": 11}, "35372": {"level": "U3", "typical_grade": 12},
       "35381": {"level": "U3", "typical_grade": None}}


# ------------------------------------------------------------------ pure functions
def test_questionnaire_sets_grade_and_level():
    fields, reasons = normalize.resolve({"grade": 10, "bagrut_code": "371", "domain": "STAT"}, {}, REF)
    assert (fields["grade"], fields["level"], fields["bagrut_code"]) == (11, "U3", "35371") and not reasons


def test_questionnaire_without_typical_grade_keeps_grade():
    fields, _ = normalize.resolve({"grade": 10, "bagrut_code": "35381", "domain": "STAT"}, {}, REF)
    assert fields["grade"] == 10


def test_grade_level_mismatch_flagged():
    _, reasons = normalize.resolve({"grade": 8, "level": "U4", "domain": "ALG"}, {}, REF)
    assert any(r.startswith("grade 8") for r in reasons)


def test_unknown_code_flagged_not_guessed():
    fields, reasons = normalize.resolve({"bagrut_code": "35173", "domain": "ALG"}, {}, REF)
    assert fields["level"] is None and "unknown questionnaire code 35173" in reasons


def test_math_similarity_separates_numbers():
    a = "פתרו את המשוואה $x^2-5x+6=0$"
    assert index.math_similarity(a, "פתרו את  המשוואה $x^2 - 5x + 6 = 0$") == 1.0
    assert index.math_similarity(a, "פתרו את המשוואה $3x^4+7=1$") < index.NEAR_DUP_MATH


def test_embedding_text_keeps_math_for_short_prose():
    assert "x^2" in index.embedding_text("פתרו: $x^2=4$", "פתרו:", [], None)
    long = "נתונה פונקציה ריבועית שגרפה חותך את ציר האיקס בשתי נקודות שונות"
    out = index.embedding_text(f"{long} $f(x)=x^2$", long, ["פרבולה"], "FUNC")
    assert "f(x)" not in out and out.endswith("נושאים: פונקציות, פרבולה")


def test_notes_roundtrip_dedupes():
    assert index.join_notes(index.split_notes("a; b") + ["b", "c"]) == "a; b; c"
    assert index.join_notes([]) is None


# ------------------------------------------------------------------ database (needs db + ollama)
@pytest.fixture
def source_file(tmp_path):
    sha = uuid.uuid4().hex + uuid.uuid4().hex
    with connect() as conn:
        fid = conn.execute("INSERT INTO source_files (sha256, file_name, file_ext, status, hints)"
                           " VALUES (%s, 'phase3-test.docx', '.docx', 'extracted', %s) RETURNING id",
                           (sha, '{"bagrut_code": "35371"}')).fetchone()["id"]
        conn.commit()
    yield fid
    with connect() as conn:
        conn.execute("DELETE FROM source_files WHERE id = %s", (fid,))
        conn.commit()


TEXT = ("בכיתה יש 30 תלמידים. ההסתברות שתלמיד שנבחר באקראי אוהב מתמטיקה היא $0.4$. "
        "א. מה ההסתברות שמבין 3 תלמידים בדיוק $2$ אוהבים מתמטיקה? ב. חשבו את $P(X\\geq 1)$.")


def test_upsert_index_and_near_duplicate(source_file, tmp_path):
    crop = tmp_path / "d.png"
    Image.new("RGB", (40, 30), "white").save(crop)
    first = upsert_exercise(source_file_id=source_file, hebrew_latex_text=TEXT, grade=10, domain="הסתברות",
                            topics=["בינומית"], diagrams=[{"file_path": str(crop), "bbox": [0, 0, 500, 500]}])
    assert first["action"] == "inserted" and first["status"] == "pending_review"
    assert (first["grade"], first["level"], first["bagrut_code"], first["domain"]) == (11, "U3", "35371", "PROB")
    assert first["diagram_count"] == 1 and first["near_duplicate_of"] is None
    assert first["indexing"]["embedded"] == 1

    twin = upsert_exercise(source_file_id=source_file, hebrew_latex_text=TEXT.replace("  ", " ") + " ",
                           domain="PROB", topics=["בינומית"])
    assert twin["near_duplicate_of"] == first["id"] and twin["needs_review"]

    other = upsert_exercise(source_file_id=source_file, domain="PROB", topics=["בינומית"],
                            hebrew_latex_text=TEXT.replace("$0.4$", "$0.75$").replace("$2$", "$1$"))
    assert other["near_duplicate_of"] is None

    # replacing the text clears the stale vector and re-checks: no longer a duplicate
    fixed = upsert_exercise(source_file_id=source_file, exercise_id=twin["id"],
                            hebrew_latex_text="שאלה אחרת לגמרי על סדרה חשבונית שבה $a_1=3$ ו-$d=2$.",
                            domain="SEQ", topics=["חשבונית"])
    assert fixed["action"] == "updated" and fixed["near_duplicate_of"] is None
    assert not any(n.startswith(index.DUP_NOTE) for n in index.split_notes(fixed["metadata_notes"]))


def test_retag_is_idempotent_and_respects_lock(source_file):
    ex = upsert_exercise(source_file_id=source_file, hebrew_latex_text=TEXT, domain="PROB")
    with connect() as conn:
        conn.execute("UPDATE exercises SET grade = 10, tags_locked = true WHERE id = %s", (ex["id"],))
        assert index.retag(conn, file_id=source_file) == 0
        conn.execute("UPDATE exercises SET tags_locked = false WHERE id = %s", (ex["id"],))
        assert index.retag(conn, file_id=source_file) == 1
        assert index.retag(conn, file_id=source_file) == 0
        assert conn.execute("SELECT grade FROM exercises WHERE id = %s", (ex["id"],)).fetchone()["grade"] == 11
        conn.rollback()


def test_upsert_rejects_bad_input(source_file):
    with pytest.raises(UpsertError):
        upsert_exercise(source_file_id=source_file, hebrew_latex_text="  ")
    with pytest.raises(UpsertError):
        upsert_exercise(source_file_id=source_file, hebrew_latex_text="x", diagrams=[{"file_path": "/nope.png"}])
