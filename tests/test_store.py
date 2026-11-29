import psycopg
import pytest

from invoice_pipeline import store


def test_insert_same_pdf_twice_returns_same_id(db_url):
    with store.connect(db_url) as conn:
        first = store.insert_document(conn, "a.pdf", b"%PDF-1 same bytes")
        second = store.insert_document(conn, "copy-of-a.pdf", b"%PDF-1 same bytes")
        assert first == second
        assert store.status_counts(conn) == {"uploaded": 1}


def test_migrate_is_idempotent(db_url):
    with store.connect(db_url) as conn:
        store.migrate(conn)
        store.migrate(conn)


def test_status_check_rejects_unknown_state(db_url):
    with store.connect(db_url) as conn:
        doc = store.insert_document(conn, "a.pdf", b"x")
        with pytest.raises(psycopg.errors.CheckViolation):
            conn.execute("UPDATE documents SET status = 'done' WHERE id = %s", (doc,))
