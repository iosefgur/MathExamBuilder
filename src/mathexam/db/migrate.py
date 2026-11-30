"""Minimal forward-only SQL migration runner.

Files in ./migrations named NNN_description.sql are applied in order, each in its own
transaction, and recorded in schema_migrations.
"""

from __future__ import annotations

from pathlib import Path

from mathexam.db import connect

MIGRATIONS_DIR = Path(__file__).parent / "migrations"


def pending(applied: set[str]) -> list[Path]:
    return [p for p in sorted(MIGRATIONS_DIR.glob("[0-9][0-9][0-9]_*.sql")) if p.stem not in applied]


def migrate() -> list[str]:
    """Apply all pending migrations and return the versions that were applied."""
    done: list[str] = []
    with connect(vector=False) as conn:
        conn.execute(
            "CREATE TABLE IF NOT EXISTS schema_migrations ("
            " version text PRIMARY KEY, applied_at timestamptz NOT NULL DEFAULT now())"
        )
        conn.commit()
        applied = {r["version"] for r in conn.execute("SELECT version FROM schema_migrations")}
        for path in pending(applied):
            with conn.transaction():
                conn.execute(path.read_text(encoding="utf-8"))
                conn.execute("INSERT INTO schema_migrations (version) VALUES (%s)", (path.stem,))
            done.append(path.stem)
    return done
