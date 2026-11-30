"""Phase 4: review queue, get/update exercise, bulk approve."""

import uuid

import pytest

from mathexam import review
from mathexam.bank import upsert_exercise
from mathexam.db import connect
from mathexam.review import ReviewError

TEXT = "נתונה הסדרה החשבונית שבה $a_1=4$ ו-$d=3$. א. מצאו את $a_{10}$. ב. חשבו את סכום עשרת האיברים הראשונים."


@pytest.fixture
def source_file():
    sha = uuid.uuid4().hex + uuid.uuid4().hex
    with connect() as conn:
        fid = conn.execute("INSERT INTO source_files (sha256, file_name, file_ext, status, hints)"
                           " VALUES (%s, 'phase4-test.docx', '.docx', 'extracted', '{}') RETURNING id",
                           (sha,)).fetchone()["id"]
        conn.commit()
    yield fid
    with connect() as conn:
        conn.execute("DELETE FROM source_files WHERE id = %s", (fid,))
        conn.commit()


def _new(fid, text=TEXT, **kw):
    kw.setdefault("domain", "SEQ")
    return upsert_exercise(source_file_id=fid, hebrew_latex_text=text, **kw)["id"]


def test_host_path_maps_bind_mounts(monkeypatch):
    import dataclasses

    settings = dataclasses.replace(review.get_settings(), host_project_dir="d:\\proj\\X")
    monkeypatch.setattr(review, "get_settings", lambda: settings)
    assert review.host_path("/data/pages/a/p001.png") == "d:\\proj\\X\\data\\pages\\a\\p001.png"
    assert review.host_path("/elsewhere/x.png") == "/elsewhere/x.png"


def test_queue_filters_and_get(source_file):
    a = _new(source_file)
    b = _new(source_file, text="פתרו את $\\frac{1}{2$")  # invalid LaTeX -> flagged
    q = review.list_review_queue(file_id=source_file)
    assert q["matching"] == 2 and [i["id"] for i in q["items"]] == [a, b]
    assert [i["id"] for i in review.list_review_queue(file_id=source_file, filter="flagged")["items"]] == [b]
    ex = review.get_exercise(a)
    assert ex["has_vector"] and ex["latex_check"]["ok"] and "embedding" not in ex
    with pytest.raises(ReviewError):
        review.list_review_queue(filter="bogus")


def test_update_rules(source_file):
    a = _new(source_file)
    with pytest.raises(ReviewError):
        review.update_exercise(a, domain="not-a-domain")
    with pytest.raises(ReviewError):
        review.update_exercise(a, status="needs_reextract")          # needs a note
    with pytest.raises(ReviewError):
        review.update_exercise(a, status="approved", hebrew_latex_text="שבור $\\frac{1}{2$")

    r = review.update_exercise(a, bagrut_code="372", topics=["חשבונית"], status="approved")
    assert (r["status"], r["bagrut_code"], r["level"], r["tags_locked"]) == ("approved", "35372", "U3", True)
    with pytest.raises(ReviewError):                                  # classifier can't touch locked tags
        review.update_exercise(a, difficulty=2, lock_tags=False)

    r = review.update_exercise(a, hebrew_latex_text=TEXT.replace("$d=3$", "$d=5$"))
    assert r["has_vector"] and r["status"] == "approved"              # vector rebuilt after the edit


def test_duplicate_and_bulk_approve(source_file):
    a = _new(source_file)
    b = _new(source_file, text=TEXT + " ")                            # near-duplicate of a
    c = _new(source_file, text="פתרו את המשוואה $2x+5=11$ ובדקו את הפתרון.", domain="ALG")
    assert review.get_exercise(b)["near_duplicate"]["id"] == a
    assert review.update_exercise(b, status="duplicate")["near_duplicate_of"] == a

    with connect() as conn:  # bulk approve covers natively extracted Word exercises only
        conn.execute("UPDATE exercises SET extraction_method = 'docx_native' WHERE source_file_id = %s",
                     (source_file,))
        conn.commit()
    with pytest.raises(ReviewError):
        review.bulk_approve()
    dry = review.bulk_approve(file_id=source_file)
    assert dry["approved"] == 0 and dry["eligible"] == 2 and dry["sample_to_check"] == [a]
    assert review.bulk_approve(file_id=source_file, sample_checked=True)["approved"] == 2
    statuses = {i["id"]: i for i in review.list_review_queue(status="approved", file_id=source_file)["items"]}
    assert set(statuses) == {a, c}
