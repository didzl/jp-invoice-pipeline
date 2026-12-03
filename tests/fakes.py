"""Test doubles shared by worker, review and web tests."""

from datetime import date

from invoice_pipeline.erp_client import ErpError
from invoice_pipeline.schema import Invoice, TaxLine
from invoice_pipeline.validate import Supplier

CLEAN = Invoice(issuer_name="株式会社ABC", registration_number="T1234567890123",
                issue_date=date(2024, 4, 1), due_date=date(2024, 4, 30), total_amount=1100,
                tax_lines=[TaxLine(rate=10, taxable_amount=1000, tax_amount=100)])


class FakeErp:
    def __init__(self, master=None, register_failures=0):
        self.master = {"T1234567890123": "株式会社ABC"} if master is None else master
        self.register_failures = register_failures
        self.keys: list[str] = []

    def find_supplier(self, reg):
        name = self.master.get(reg)
        return Supplier(name) if name else None

    def register(self, inv, key):
        self.keys.append(key)
        if self.register_failures:
            self.register_failures -= 1
            raise ErpError("503: down")
        return "ERP-000001"


def doc_in_review(conn, pdf: bytes = b"%PDF a") -> int:
    """Insert a document and run both worker stages with an empty supplier master, so it lands in needs_review."""
    from invoice_pipeline import store, worker
    from invoice_pipeline.extract import Extraction

    doc = store.insert_document(conn, "a.pdf", pdf)
    deps = worker.WorkerDeps(
        extract=lambda path: Extraction(invoice=CLEAN, input_tokens=1, output_tokens=1, latency_s=0.0,
                                        model="claude-haiku-5-5"),
        erp=FakeErp(master={}),
    )
    worker.process_one(conn, deps)
    worker.process_one(conn, deps)
    return doc
