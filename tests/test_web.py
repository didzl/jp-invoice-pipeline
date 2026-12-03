import pytest
from fastapi.testclient import TestClient

from fakes import CLEAN, FakeErp, doc_in_review
from invoice_pipeline import store
from invoice_pipeline.web.app import create_app

FORM = {
    "issuer_name": "株式会社ABC", "registration_number": "T1234567890123",
    "issue_date": "2024-04-01", "due_date": "2024-04-30", "total_amount": "1100",
    "tax8_taxable": "", "tax8_tax": "", "tax10_taxable": "1000", "tax10_tax": "100",
}


@pytest.fixture
def client(db_url):
    return TestClient(create_app(lambda: store.connect(db_url), FakeErp()), follow_redirects=False)


def _status(db_url, doc):
    with store.connect(db_url) as conn:
        return conn.execute("SELECT status FROM documents WHERE id = %s", (doc,)).fetchone()["status"]


def _review_doc(db_url) -> int:
    with store.connect(db_url) as conn:
        return doc_in_review(conn)


def test_upload_and_list(client):
    files = [("files", ("a.pdf", b"%PDF-1.4 a", "application/pdf")),
             ("files", ("b.pdf", b"%PDF-1.4 b", "application/pdf"))]
    r = client.post("/upload", files=files)
    assert r.status_code == 303
    page = client.get("/").text
    assert "a.pdf" in page and "b.pdf" in page
    assert "uploaded: 2" in page
    bad = client.post("/upload", files=[("files", ("x.txt", b"hello", "text/plain"))])
    assert bad.status_code == 400


def test_status_filter(client, db_url):
    with store.connect(db_url) as conn:
        keep = store.insert_document(conn, "keep.pdf", b"%PDF-1.4 k")
        store.insert_document(conn, "other.pdf", b"%PDF-1.4 o")
        conn.execute("UPDATE documents SET status = 'rejected' WHERE id = %s", (keep,))
        conn.commit()
    page = client.get("/?status=rejected").text
    assert "keep.pdf" in page and "other.pdf" not in page


def test_document_page_has_pdf_and_prefilled_form(client, db_url):
    doc = _review_doc(db_url)
    page = client.get(f"/documents/{doc}").text
    assert f"/documents/{doc}/pdf" in page
    assert 'value="T1234567890123"' in page
    assert "supplier_match" in page
    pdf = client.get(f"/documents/{doc}/pdf")
    assert pdf.headers["content-type"] == "application/pdf"
    assert client.get("/documents/999999").status_code == 404


def test_approve_form_registers(client, db_url):
    doc = _review_doc(db_url)
    r = client.post(f"/documents/{doc}/approve", data=FORM)
    assert r.status_code == 200
    assert "ERP-000001" in r.text
    assert _status(db_url, doc) == "registered"


def test_approve_form_shows_failures_and_keeps_input(client, db_url):
    doc = _review_doc(db_url)
    r = client.post(f"/documents/{doc}/approve", data={**FORM, "total_amount": "9999"})
    assert "tax_sum" in r.text
    assert 'value="9999"' in r.text
    assert _status(db_url, doc) == "needs_review"


def test_approve_form_rejects_bad_number(client, db_url):
    doc = _review_doc(db_url)
    r = client.post(f"/documents/{doc}/approve", data={**FORM, "total_amount": "abc"})
    assert r.status_code == 422
    assert "Invalid input" in r.text and "total_amount" in r.text


def test_approve_erp_down_is_502(db_url):
    doc = _review_doc(db_url)
    client = TestClient(create_app(lambda: store.connect(db_url), FakeErp(register_failures=1)))
    r = client.post(f"/documents/{doc}/approve", data=FORM)
    assert r.status_code == 502
    assert _status(db_url, doc) == "needs_review"


def test_reject_form(client, db_url):
    doc = _review_doc(db_url)
    r = client.post(f"/documents/{doc}/reject", data={"note": "duplicate"})
    assert r.status_code == 200
    assert _status(db_url, doc) == "rejected"
    assert client.post(f"/documents/{doc}/reject", data={"note": "again"}).status_code == 409
