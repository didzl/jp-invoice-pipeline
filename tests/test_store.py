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


def test_status_check_accepts_rejected(db_url):
    with store.connect(db_url) as conn:
        doc = store.insert_document(conn, "a.pdf", b"x")
        conn.execute("UPDATE documents SET status = 'rejected' WHERE id = %s", (doc,))


def test_migrate_concurrently(db_url):
    import threading

    errors, barrier = [], threading.Barrier(2)

    def go():
        try:
            with store.connect(db_url) as conn:
                barrier.wait()
                store.migrate(conn)
        except Exception as e:  # noqa: BLE001
            errors.append(e)

    threads = [threading.Thread(target=go) for _ in range(2)]
    for t in threads:
        t.start()
    for t in threads:
        t.join()
    assert errors == []


def test_default_url_uses_ipv4_loopback():
    # Compose publishes Postgres on 127.0.0.1 only; "localhost" tries ::1 first and waits out connect_timeout.
    assert "@127.0.0.1:" in store.DEFAULT_URL
