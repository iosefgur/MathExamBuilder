"""Phase 8: web API (search, exercise, diagram, compile, exports)."""

import uuid
from pathlib import Path

import pytest
from PIL import Image
from starlette.testclient import TestClient

from mathexam.bank import upsert_exercise
from mathexam.config import get_settings
from mathexam.db import connect
from mathexam.web.app import app

WORD = "פרפרוניםמעופפים"


@pytest.fixture(scope="module")
def client():
    return TestClient(app)


@pytest.fixture
def ex():
    sha = uuid.uuid4().hex + uuid.uuid4().hex
    with connect() as conn:
        fid = conn.execute("INSERT INTO source_files (sha256, file_name, file_ext, status, hints)"
                           " VALUES (%s, 'phase8-test.docx', '.docx', 'extracted', '{}') RETURNING id",
                           (sha,)).fetchone()["id"]
        conn.commit()
    fig = get_settings().data_dir / "diagrams" / f"pytest_{sha[:8]}.png"
    fig.parent.mkdir(parents=True, exist_ok=True)
    Image.new("RGB", (40, 30), "white").save(fig)
    eid = upsert_exercise(source_file_id=fid, hebrew_latex_text=f"בגינה {WORD}. א. פתרו $x^2=9$.", domain="ALG",
                          grade=9, topics=[WORD], solution_text=r"$x=\pm 3$",
                          diagrams=[{"file_path": str(fig), "kind": "diagram"}])["id"]
    yield eid
    with connect() as conn:
        for r in conn.execute("SELECT options FROM exports WHERE %s = ANY(exercise_ids)", (eid,)).fetchall():
            for f in r["options"].get("files", []):
                Path(f).unlink(missing_ok=True)
        conn.execute("DELETE FROM exports WHERE %s = ANY(exercise_ids)", (eid,))
        conn.execute("DELETE FROM source_files WHERE id = %s", (fid,))
        conn.commit()
    fig.unlink(missing_ok=True)


def test_index_and_meta(client):
    assert "מאגר התרגילים" in client.get("/").text
    m = client.get("/api/meta").json()
    assert m["total"] >= 0 and {"domains", "grades", "topics", "sources", "statuses"} <= set(m)


def test_search_exercise_diagram(client, ex):
    r = client.get("/api/search", params={"q": WORD, "grade": "ט", "domain": "ALG", "topic": WORD}).json()
    assert r["results"][0]["id"] == ex and WORD in r["results"][0]["text"]
    assert r["filters"]["require_topics"] == [WORD]
    assert client.get("/api/search", params={"grade": "יג"}).status_code == 400
    e = client.get(f"/api/exercise/{ex}").json()
    assert e["domain_he"] == "אלגברה" and e["diagrams"][0]["url"] == f"/api/diagram/{ex}/1"
    assert "path" not in e["diagrams"][0]
    assert client.get(e["diagrams"][0]["url"]).headers["content-type"] == "image/png"
    assert client.get("/api/exercise/999999999").status_code == 404


def test_compile_and_download(client, ex):
    assert client.post("/api/compile", json={"exercise_ids": [ex]}).status_code == 400  # not approved
    r = client.post("/api/compile", json={"exercise_ids": [ex], "header_info": {"title": "בדיקה"},
                                          "output_path": f"pytest_{uuid.uuid4().hex[:6]}.docx",
                                          "options": {"allow_unapproved": True, "answer_key": True}}).json()
    assert [f["kind"] for f in r["files"]] == ["exam", "answers"]
    d = client.get(r["files"][0]["url"])
    assert d.status_code == 200 and d.content[:2] == b"PK"
    assert client.get("/api/exports/../../etc/passwd").status_code in (403, 404)
