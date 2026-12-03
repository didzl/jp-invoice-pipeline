"""Human review actions. A reviewer's invoice goes through the same rules as the model's."""

import psycopg
from psycopg.types.json import Jsonb

from invoice_pipeline.schema import Invoice
from invoice_pipeline.validate import RuleFailure
from invoice_pipeline.worker import settle


class NotReviewable(Exception):
    """The document is not waiting for review (already handled, or never needed it)."""


def _lock_for_review(conn: psycopg.Connection, doc_id: int) -> dict:
    row = conn.execute("SELECT id, status, sha256 FROM documents WHERE id = %s FOR UPDATE", (doc_id,)).fetchone()
    if row is None or row["status"] != "needs_review":
        raise NotReviewable(row["status"] if row else "missing")
    return row


def approve(conn: psycopg.Connection, doc_id: int, inv: Invoice, erp) -> list[RuleFailure]:
    """Save the reviewer's invoice and settle it. [] means registered; an ErpError rolls everything back."""
    with conn.transaction():
        row = _lock_for_review(conn, doc_id)
        conn.execute("UPDATE documents SET corrected = %s WHERE id = %s",
                     (Jsonb(inv.model_dump(mode="json")), doc_id))
        return settle(conn, doc_id, row["sha256"], inv, erp)


def reject(conn: psycopg.Connection, doc_id: int, note: str) -> None:
    with conn.transaction():
        _lock_for_review(conn, doc_id)
        conn.execute("UPDATE documents SET status = 'rejected', review_note = %s, updated_at = now() WHERE id = %s",
                     (note, doc_id))


def current_invoice(row: dict) -> Invoice:
    return Invoice.model_validate(row["corrected"] or row["extraction"]["invoice"])
