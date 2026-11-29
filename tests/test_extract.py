import random
from datetime import date
from types import SimpleNamespace

import pydantic
import pytest

from invoice_pipeline.extract import ExtractionError, extract_from_pdf, extract_from_text
from invoice_pipeline.schema import Invoice, TaxLine
from invoice_pipeline.synth import random_invoice, render_pdf

INV = Invoice(
    issuer_name="株式会社テスト",
    registration_number="T1234567890123",
    issue_date=date(2024, 4, 1),
    due_date=date(2024, 4, 30),
    total_amount=1100,
    tax_lines=[TaxLine(rate=10, taxable_amount=1000, tax_amount=100)],
)


class FakeClient:
    def __init__(self, parsed=INV, stop_reason="end_turn", raises=None):
        self.kw = None
        self._resp = SimpleNamespace(
            parsed_output=parsed,
            stop_reason=stop_reason,
            usage=SimpleNamespace(input_tokens=1200, output_tokens=150),
        )
        self._raises = raises
        self.messages = SimpleNamespace(parse=self._parse)

    def _parse(self, **kw):
        self.kw = kw
        if self._raises:
            raise self._raises
        return self._resp


def test_extract_from_text_returns_invoice_and_usage():
    ex = extract_from_text("請求書 ...", FakeClient(), "claude-haiku-5-5")
    assert ex.invoice == INV
    assert (ex.input_tokens, ex.output_tokens) == (1200, 150)
    assert ex.model == "claude-haiku-5-5"
    assert ex.latency_s >= 0


def test_request_uses_schema_and_mentions_iso_dates():
    client = FakeClient()
    extract_from_text("請求書 ...", client, "claude-haiku-5-5")
    assert client.kw["output_format"] is Invoice
    assert client.kw["model"] == "claude-haiku-5-5"
    assert "YYYY-MM-DD" in client.kw["system"]
    assert "令和" in client.kw["system"]


def test_missing_parsed_output_raises():
    with pytest.raises(ExtractionError):
        extract_from_text("x", FakeClient(parsed=None), "claude-haiku-5-5")


def test_refusal_raises():
    with pytest.raises(ExtractionError):
        extract_from_text("x", FakeClient(stop_reason="refusal"), "claude-haiku-5-5")


def test_invalid_output_raises():
    try:
        TaxLine(rate=5, taxable_amount=1, tax_amount=1)
    except pydantic.ValidationError as e:
        err = e
    with pytest.raises(ExtractionError):
        extract_from_text("x", FakeClient(raises=err), "claude-haiku-5-5")


def test_extract_from_pdf_sends_document_block(tmp_path):
    p = tmp_path / "a.pdf"
    render_pdf(random_invoice(random.Random(1)), "a", p)
    client = FakeClient()
    extract_from_pdf(p, client, "claude-haiku-5-5")
    content = client.kw["messages"][0]["content"]
    assert content[0]["type"] == "document"
    assert content[0]["source"]["media_type"] == "application/pdf"
    assert "\n" not in content[0]["source"]["data"]
