"""Phase 0 acceptance checks. Run inside the container: scripts/dc.ps1 exec mcp pytest -q"""

import shutil

import pytest

from mathexam import embeddings
from mathexam.config import get_settings
from mathexam.db import connect
from mathexam.db.migrate import MIGRATIONS_DIR, pending

EXPECTED_TABLES = {
    "ref_level", "ref_domain", "ref_source_type", "ref_bagrut", "ingestion_jobs",
    "source_files", "source_file_locations", "exams", "exercises", "diagrams", "exports",
}


def test_extensions_and_tables():
    with connect() as conn:
        exts = {r["extname"] for r in conn.execute("SELECT extname FROM pg_extension")}
        tables = {r["tablename"] for r in conn.execute(
            "SELECT tablename FROM pg_tables WHERE schemaname = 'public'")}
    assert {"vector", "pg_trgm"} <= exts
    assert EXPECTED_TABLES <= tables


def test_migrations_up_to_date():
    with connect() as conn:
        applied = {r["version"] for r in conn.execute("SELECT version FROM schema_migrations")}
    assert pending(applied) == [], f"unapplied migrations in {MIGRATIONS_DIR}"


def test_reference_seed():
    with connect() as conn:
        levels = {r["code"] for r in conn.execute("SELECT code FROM ref_level")}
        b183 = conn.execute("SELECT level, verified FROM ref_bagrut WHERE code = '35183'").fetchone()
    assert {"U3", "U4", "U5", "MS_A"} <= levels
    assert b183 == {"level": "U4", "verified": True}


def test_hebrew_roundtrip_and_constraints():
    """Hebrew text survives a round trip, and the grade CHECK constraint rejects bad values."""
    with connect() as conn, conn.transaction(force_rollback=True):
        fid = conn.execute(
            "INSERT INTO source_files (sha256, file_name, file_ext) VALUES (%s, %s, %s) RETURNING id",
            ("0" * 64, "מתכונת 1.docx", ".docx"),
        ).fetchone()["id"]
        text = "פתור את המשוואה $x^2-5x+6=0$"
        row = conn.execute(
            "INSERT INTO exercises (source_file_id, hebrew_latex_text, plain_text, grade, level)"
            " VALUES (%s, %s, %s, 12, 'U3') RETURNING hebrew_latex_text",
            (fid, text, "פתור את המשוואה"),
        ).fetchone()
        assert row["hebrew_latex_text"] == text
        with pytest.raises(Exception), conn.transaction():
            conn.execute("INSERT INTO exercises (source_file_id, hebrew_latex_text, grade)"
                         " VALUES (%s, 'x', 13)", (fid,))


@pytest.mark.ollama
def test_embedding_dimension():
    if not embeddings.model_available():
        pytest.skip("bge-m3 not pulled yet: python -m mathexam pull-model")
    v = embeddings.embed_one("משוואה ריבועית ופרבולה")
    assert len(v) == embeddings.EMBED_DIM


def test_vector_similarity_query():
    with connect() as conn:
        d = conn.execute("SELECT '[1,0,0]'::vector <=> '[0,1,0]'::vector AS d").fetchone()["d"]
    assert d == pytest.approx(1.0)


@pytest.mark.nas
def test_nas_mount_shows_questionnaire_folders():
    root = get_settings().nas_library_root
    if not root.exists():
        pytest.skip(f"NAS not mounted at {root}")
    names = {p.name for p in root.iterdir()}
    assert {"371", "801"} <= names


def test_local_library_mounted():
    lib = get_settings().local_library
    assert lib.is_dir() and any(lib.rglob("*.docx"))


def test_conversion_tools_and_assets():
    assert shutil.which("pandoc"), "pandoc missing"
    assert shutil.which("soffice"), "LibreOffice missing"
    assert get_settings().mml2omml_xsl.is_file()
