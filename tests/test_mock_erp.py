from datetime import date

import pytest
from fastapi.testclient import TestClient

from invoice_pipeline.erp_client import ErpClient, ErpError
from invoice_pipeline.schema import Invoice, TaxLine
from mock_erp.app import create_app

SUPPLIERS = [{"registration_number": "T1234567890123", "name": "株式会社ABC"}]


def _inv(**overrides) -> Invoice:
    base = dict(issuer_name="株式会社ABC", registration_number="T1234567890123",
                issue_date=date(2024, 4, 1), due_date=None, total_amount=1100,
                tax_lines=[TaxLine(rate=10, taxable_amount=1000, tax_amount=100)])
    return Invoice(**{**base, **overrides})


@pytest.fixture
def http():
    return TestClient(create_app(SUPPLIERS))


def test_find_supplier_hit_and_miss(http):
    erp = ErpClient(http)
    assert erp.find_supplier("T1234567890123") == "株式会社ABC"
    assert erp.find_supplier("T0000000000000") is None


def test_same_key_replays_same_invoice(http):
    erp = ErpClient(http)
    first = erp.register(_inv(), "k1")
    assert erp.register(_inv(), "k1") == first == "ERP-000001"
    assert erp.register(_inv(), "k2") == "ERP-000002"


def test_same_key_different_body_conflicts(http):
    erp = ErpClient(http)
    erp.register(_inv(), "k1")
    with pytest.raises(ErpError, match="409"):
        erp.register(_inv(total_amount=2200), "k1")


def test_missing_key_is_400(http):
    assert http.post("/invoices", json=_inv().model_dump(mode="json")).status_code == 400


def test_unknown_supplier_is_422(http):
    body = _inv(registration_number="T0000000000000").model_dump(mode="json")
    assert http.post("/invoices", json=body, headers={"Idempotency-Key": "k"}).status_code == 422


def test_find_supplier_with_slash_is_a_miss_not_a_wrong_route():
    import httpx

    seen = []

    def handler(request):
        seen.append(request.url.raw_path.decode())
        return httpx.Response(404)

    erp = ErpClient(httpx.Client(base_url="http://erp", transport=httpx.MockTransport(handler)))
    assert erp.find_supplier("T12/34") is None
    assert seen == ["/suppliers/T12%2F34"]
