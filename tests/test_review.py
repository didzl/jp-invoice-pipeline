import pytest

from fakes import CLEAN, FakeErp, doc_in_review
from invoice_pipeline import review, store
from invoice_pipeline.erp_client import ErpError


def _row(conn, doc):
    return conn.execute("SELECT * FROM documents WHERE id = %s", (doc,)).fetchone()


def test_approve_with_fix_registers(db_url):
    with store.connect(db_url) as conn:
        doc = doc_in_review(conn)
        original = _row(conn, doc)["extraction"]
        assert review.approve(conn, doc, CLEAN, FakeErp()) == []
        row = _row(conn, doc)
        assert row["status"] == "registered"
        assert row["corrected"]["issuer_name"] == "株式会社ABC"
        assert row["extraction"] == original
        assert row["failures"] is None


def test_approve_with_remaining_failure_stays_in_review(db_url):
    with store.connect(db_url) as conn:
        doc = doc_in_review(conn)
        erp = FakeErp()
        failures = review.approve(conn, doc, CLEAN.model_copy(update={"total_amount": 9999}), erp)
        assert [f.rule for f in failures] == ["tax_sum"]
        row = _row(conn, doc)
        assert row["status"] == "needs_review"
        assert row["corrected"]["total_amount"] == 9999
        assert erp.keys == []


def test_approve_only_from_needs_review(db_url):
    with store.connect(db_url) as conn:
        doc = doc_in_review(conn)
        erp = FakeErp()
        review.approve(conn, doc, CLEAN, erp)
        with pytest.raises(review.NotReviewable):
            review.approve(conn, doc, CLEAN, erp)
        assert len(erp.keys) == 1


def test_approve_erp_error_leaves_doc_untouched(db_url):
    with store.connect(db_url) as conn:
        doc = doc_in_review(conn)
        with pytest.raises(ErpError):
            review.approve(conn, doc, CLEAN, FakeErp(register_failures=1))
        row = _row(conn, doc)
        assert row["status"] == "needs_review"
        assert row["corrected"] is None


def test_reject_sets_state_and_note(db_url):
    with store.connect(db_url) as conn:
        doc = doc_in_review(conn)
        review.reject(conn, doc, "duplicate of #3")
        row = _row(conn, doc)
        assert (row["status"], row["review_note"]) == ("rejected", "duplicate of #3")
        with pytest.raises(review.NotReviewable):
            review.reject(conn, doc, "again")


def test_current_invoice_prefers_corrected(db_url):
    with store.connect(db_url) as conn:
        doc = doc_in_review(conn)
        assert review.current_invoice(_row(conn, doc)) == CLEAN
        review.approve(conn, doc, CLEAN.model_copy(update={"total_amount": 9999}), FakeErp())
        assert review.current_invoice(_row(conn, doc)).total_amount == 9999
