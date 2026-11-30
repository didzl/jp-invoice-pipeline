from datetime import date

from invoice_pipeline import store, worker
from invoice_pipeline.erp_client import ErpError
from invoice_pipeline.extract import Extraction, ExtractionError
from invoice_pipeline.schema import Invoice, TaxLine

CLEAN = Invoice(issuer_name="株式会社ABC", registration_number="T1234567890123",
                issue_date=date(2024, 4, 1), due_date=date(2024, 4, 30), total_amount=1100,
                tax_lines=[TaxLine(rate=10, taxable_amount=1000, tax_amount=100)])


class FakeErp:
    def __init__(self, master=None, register_failures=0):
        self.master = {"T1234567890123": "株式会社ABC"} if master is None else master
        self.register_failures = register_failures
        self.keys: list[str] = []

    def find_supplier(self, reg):
        return self.master.get(reg)

    def register(self, inv, key):
        self.keys.append(key)
        if self.register_failures:
            self.register_failures -= 1
            raise ErpError("503: down")
        return "ERP-000001"


def _deps(erp=None, extract=None, calls=None):
    def ok(path):
        if calls is not None:
            calls.append(path)
        return Extraction(invoice=CLEAN, input_tokens=1000, output_tokens=100, latency_s=0.1,
                          model="claude-haiku-5-5")
    return worker.WorkerDeps(extract=extract or ok, erp=erp or FakeErp())


def _row(conn, doc_id):
    return conn.execute("SELECT *, next_attempt_at > now() AS waiting FROM documents WHERE id = %s",
                        (doc_id,)).fetchone()


def test_happy_path_registers(db_url):
    with store.connect(db_url) as conn:
        doc = store.insert_document(conn, "a.pdf", b"%PDF a")
        deps = _deps()
        assert worker.process_one(conn, deps) == doc
        assert _row(conn, doc)["status"] == "extracted"
        assert worker.process_one(conn, deps) == doc
        row = _row(conn, doc)
        assert row["status"] == "registered"
        assert row["erp_invoice_id"] == "ERP-000001"
        assert row["extraction"]["cost_usd"] > 0
        assert worker.process_one(conn, deps) is None


def test_rule_failure_goes_to_review_and_skips_erp(db_url):
    with store.connect(db_url) as conn:
        doc = store.insert_document(conn, "a.pdf", b"%PDF a")
        erp = FakeErp(master={})
        worker.process_one(conn, _deps(erp))
        worker.process_one(conn, _deps(erp))
        row = _row(conn, doc)
        assert row["status"] == "needs_review"
        assert row["failures"][0]["rule"] == "supplier_match"
        assert erp.keys == []


def test_poison_doc_fails_after_max_attempts(db_url):
    def boom(path):
        raise ExtractionError("model returned nothing")

    with store.connect(db_url) as conn:
        doc = store.insert_document(conn, "a.pdf", b"%PDF a")
        deps = _deps(extract=boom)
        assert worker.process_one(conn, deps) == doc
        row = _row(conn, doc)
        assert (row["status"], row["attempts"], row["waiting"]) == ("uploaded", 1, True)
        assert worker.process_one(conn, deps) is None  # not due yet
        for _ in range(2):
            conn.execute("UPDATE documents SET next_attempt_at = now() WHERE id = %s", (doc,))
            conn.commit()
            worker.process_one(conn, deps)
        row = _row(conn, doc)
        assert (row["status"], row["attempts"]) == ("failed", 3)
        assert row["last_error"].startswith("ExtractionError")


def test_stage_b_retry_uses_same_idempotency_key(db_url):
    with store.connect(db_url) as conn:
        doc = store.insert_document(conn, "a.pdf", b"%PDF a")
        sha = _row(conn, doc)["sha256"]
        erp, calls = FakeErp(register_failures=1), []
        deps = _deps(erp, calls=calls)
        worker.process_one(conn, deps)          # stage A
        worker.process_one(conn, deps)          # stage B fails
        assert _row(conn, doc)["status"] == "extracted"
        conn.execute("UPDATE documents SET next_attempt_at = now() WHERE id = %s", (doc,))
        conn.commit()
        worker.process_one(conn, deps)          # stage B retried
        assert _row(conn, doc)["status"] == "registered"
        assert erp.keys == [f"invoice-{sha}"] * 2
        assert len(calls) == 1


def test_skip_locked_second_worker_gets_other_doc(db_url):
    with store.connect(db_url) as conn1, store.connect(db_url) as conn2:
        first = store.insert_document(conn1, "a.pdf", b"%PDF a")
        second = store.insert_document(conn1, "b.pdf", b"%PDF b")
        assert worker.claim(conn1)["id"] == first      # conn1 now holds the row lock
        assert worker.process_one(conn2, _deps()) == second
        conn1.rollback()
        assert _row(conn2, first)["status"] == "uploaded"


def test_registers_with_normalized_registration_number(db_url):
    noisy = CLEAN.model_copy(update={"registration_number": "Ｔ1234 567890123"})

    class StrictErp(FakeErp):
        def register(self, inv, key):
            assert inv.registration_number == "T1234567890123", inv.registration_number
            return super().register(inv, key)

    def extract(path):
        return Extraction(invoice=noisy, input_tokens=1, output_tokens=1, latency_s=0.0, model="claude-haiku-5-5")

    with store.connect(db_url) as conn:
        doc = store.insert_document(conn, "a.pdf", b"%PDF a")
        deps = worker.WorkerDeps(extract=extract, erp=StrictErp())
        worker.process_one(conn, deps)
        worker.process_one(conn, deps)
        assert _row(conn, doc)["status"] == "registered"


def test_run_reconnects_after_connection_loss(monkeypatch):
    import psycopg

    class FakeConn:
        closed = False

        def close(self):
            self.closed = True

    conns, outcomes = [], [psycopg.OperationalError("server closed the connection"), 7, None]

    def connect():
        conns.append(FakeConn())
        return conns[-1]

    def process_one(conn, deps):
        result = outcomes.pop(0)
        if isinstance(result, Exception):
            raise result
        return result

    monkeypatch.setattr(worker, "process_one", process_one)
    monkeypatch.setattr(worker.store, "status_counts", lambda conn: {})
    worker.run(_deps(), once=True, poll=0, connect=connect)
    assert len(conns) == 2 and conns[0].closed
    assert outcomes == []
