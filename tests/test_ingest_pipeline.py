"""End-to-end pipeline test on a temporary folder: skip rules, dedupe, .doc conversion, idempotency."""

import os
import shutil
import subprocess
from pathlib import Path

import pytest
from docx import Document

from mathexam.db import connect
from mathexam.ingest.pipeline import run


def _make_docx(path: Path, text: str) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    d = Document()
    d.add_paragraph(text)
    d.save(path)


@pytest.fixture
def tree(tmp_path):
    root = tmp_path / "src_root"
    main = root / "371" / "מתכונת 1 - שאלון 371.docx"
    _make_docx(main, "פתור את המשוואה x^2-5x+6=0")
    (root / "371" / "מתכונת 1 - שאלון 371.pdf").write_bytes(b"%PDF-1.4 twin")          # twin, skipped
    (root / "371" / "copy").mkdir()
    shutil.copyfile(main, root / "371" / "copy" / "עותק.docx")                         # same content
    (root / "Nushaot").mkdir()
    (root / "Nushaot" / "נוסחאות.pdf").write_bytes(b"%PDF-1.4 formulas")               # excluded folder
    _make_docx(root / "mivhanim_2024-2025" / "עבודה רוסית.docx", "русский")            # language
    (root / "Thumbs.db").write_bytes(b"x")                                              # system
    (root / "x.pptx").write_bytes(b"pk")                                                # unsupported
    (root / "scan.jpg").write_bytes(b"\xff\xd8\xff fake jpeg")
    # a real legacy .doc, made with LibreOffice from a .docx
    src = tmp_path / "legacy.docx"
    _make_docx(src, "שאלה ישנה")
    subprocess.run(["soffice", f"-env:UserInstallation=file://{tmp_path}/lo", "--headless",
                    "--convert-to", "doc", "--outdir", str(tmp_path), str(src)],
                   check=True, capture_output=True, timeout=180)
    (root / "old").mkdir()
    shutil.move(str(tmp_path / "legacy.doc"), root / "old" / "ישן.doc")
    yield root
    with connect() as conn:  # remove everything this test registered
        conn.execute(
            "DELETE FROM source_files WHERE id IN (SELECT source_file_id FROM source_file_locations"
            " WHERE source_uri LIKE %s)", (f"{root}%",))
        conn.commit()


def test_pipeline_dry_run_then_ingest_then_idempotent(tree):
    dry = run(str(tree), dry_run=True)["counts"]
    assert dry["scanned"] == 9
    assert dry["new"] == 3                    # main docx, legacy .doc, jpg
    assert dry["duplicate_content"] == 1      # the copy, caught within the dry run
    for reason in ("twin", "excluded", "language", "system", "unsupported"):
        assert dry[f"skipped_{reason}"] == 1, reason
    with connect() as conn:  # a dry run changes nothing
        n = conn.execute("SELECT count(*) AS n FROM source_file_locations WHERE source_uri LIKE %s",
                         (f"{tree}%",)).fetchone()["n"]
    assert n == 0

    real_run = run(str(tree), priority=7)
    real = real_run["counts"]
    assert real["new"] == 3 and real["duplicate_content"] == 1 and "failed" not in real
    assert len(real_run["file_ids"]) == 3                       # every registered file is reported
    with connect() as conn:
        prios = {r["priority"] for r in conn.execute(
            "SELECT priority FROM source_files WHERE id = ANY(%s)", (real_run["file_ids"],))}
    assert prios == {7}

    with connect() as conn:
        rows = conn.execute(
            "SELECT f.file_ext, f.status, f.staged_path, f.hints, count(l.id) AS locs"
            "  FROM source_files f JOIN source_file_locations l ON l.source_file_id = f.id"
            " WHERE l.source_uri LIKE %s GROUP BY f.id", (f"{tree}%",)).fetchall()
    by_ext = {r["file_ext"]: r for r in rows}
    assert all(r["status"] == "staged" for r in rows)
    assert by_ext[".docx"]["locs"] == 2                                   # original + copy
    assert by_ext[".docx"]["hints"]["bagrut_code"] == "35371"
    assert by_ext[".doc"]["staged_path"].endswith(".docx")                # converted by LibreOffice
    assert Path(by_ext[".doc"]["staged_path"]).is_file()

    again = run(str(tree))["counts"]
    assert again["known"] == 4 and "new" not in again                     # nothing re-processed

    # editing a file gives new content, so it's registered again
    edited_path = tree / "371" / "copy" / "עותק.docx"
    _make_docx(edited_path, "גרסה מעודכנת")
    st = edited_path.stat()
    os.utime(edited_path, (st.st_atime, st.st_mtime + 60))  # same-second rewrites must still count as changed
    edited = run(str(tree))["counts"]
    assert edited["new"] == 1 and edited["known"] == 3


def test_same_content_different_bytes_is_duplicate(tmp_path):
    """Like two Google Docs exports of the same document: the bytes differ, word/document.xml is the same."""
    root = tmp_path / "fp_root"
    a, b = root / "a.docx", root / "b" / "b.docx"
    for path, title in ((a, "export 1"), (b, "export 2")):
        path.parent.mkdir(parents=True, exist_ok=True)
        d = Document()
        d.add_paragraph("מתכונת 1 - שאלון 371")
        d.core_properties.title = title  # different metadata, so different bytes
        d.save(path)
    assert a.read_bytes() != b.read_bytes()
    try:
        assert run(str(root), dry_run=True)["counts"]["duplicate_content"] == 1
        counts = run(str(root))["counts"]
        assert counts["new"] == 1 and counts["duplicate_content"] == 1
    finally:
        with connect() as conn:
            conn.execute("DELETE FROM source_files WHERE id IN (SELECT source_file_id FROM"
                         " source_file_locations WHERE source_uri LIKE %s)", (f"{root}%",))
            conn.commit()
