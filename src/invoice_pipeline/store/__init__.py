"""PostgreSQL document store. Raw SQL on purpose: the queue semantics are the point."""

import hashlib
import os
from importlib.resources import files

import psycopg
from psycopg.rows import dict_row

DEFAULT_URL = "postgresql://invoice:invoice@127.0.0.1:5432/invoice"


def default_url() -> str:
    return os.environ.get("DATABASE_URL", DEFAULT_URL)


def connect(url: str | None = None) -> psycopg.Connection:
    # Without a timeout a refused localhost connect on Windows is retried and hangs indefinitely.
    return psycopg.connect(url or default_url(), row_factory=dict_row, connect_timeout=5)


MIGRATION_LOCK = 7_324_001


def migrate(conn: psycopg.Connection) -> None:
    # web and worker both migrate at start; the lock makes concurrent ALTER TABLEs take turns.
    conn.execute("SELECT pg_advisory_xact_lock(%s)", (MIGRATION_LOCK,))
    conn.execute(files(__package__).joinpath("schema.sql").read_text(encoding="utf-8"))
    conn.commit()


def insert_document(conn: psycopg.Connection, filename: str, pdf: bytes) -> int:
    """Insert a PDF as `uploaded`. The same bytes uploaded again return the existing row's id."""
    sha = hashlib.sha256(pdf).hexdigest()
    row = conn.execute(
        "INSERT INTO documents (filename, sha256, pdf) VALUES (%s, %s, %s)"
        " ON CONFLICT (sha256) DO NOTHING RETURNING id",
        (filename, sha, pdf),
    ).fetchone()
    if row is None:
        row = conn.execute("SELECT id FROM documents WHERE sha256 = %s", (sha,)).fetchone()
    conn.commit()
    return row["id"]


def status_counts(conn: psycopg.Connection) -> dict[str, int]:
    rows = conn.execute("SELECT status, count(*) AS n FROM documents GROUP BY status").fetchall()
    return {r["status"]: r["n"] for r in rows}
