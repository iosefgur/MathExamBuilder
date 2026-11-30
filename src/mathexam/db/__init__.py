"""Database access helpers (psycopg 3 + pgvector)."""

from __future__ import annotations

from contextlib import contextmanager
from typing import Iterator

import psycopg
from pgvector.psycopg import register_vector
from psycopg.rows import dict_row

from mathexam.config import get_settings


@contextmanager
def connect(*, vector: bool = True) -> Iterator[psycopg.Connection]:
    """Open a connection with dict rows. The pgvector type is registered when the extension exists."""
    with psycopg.connect(get_settings().database_url, row_factory=dict_row) as conn:
        if vector:
            try:
                register_vector(conn)
            except psycopg.ProgrammingError:
                conn.rollback()  # the extension isn't installed yet (before the first migration)
        yield conn
