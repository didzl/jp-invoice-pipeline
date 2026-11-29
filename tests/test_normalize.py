from datetime import date

from invoice_pipeline.normalize import FIELDS, flatten, normalize_text, parse_amount
from invoice_pipeline.schema import Invoice, TaxLine


def test_parse_amount_variants():
    assert parse_amount("¥1,100") == 1100
    assert parse_amount("１，１００円") == 1100
    assert parse_amount("1100") == 1100


def test_normalize_text_fullwidth_and_spaces():
    assert normalize_text("株式会社　ＡＢＣ ") == "株式会社ABC"
    assert normalize_text(None) is None


def test_flatten_treats_dash_registration_as_missing():
    for dash in ("-", "－", "ー", " "):
        inv = Invoice(issuer_name="A", registration_number=dash, issue_date=date(2024, 4, 1),
                      due_date=None, total_amount=0, tax_lines=[])
        assert flatten(inv)["registration_number"] is None


def test_flatten_keys_and_missing_rate():
    inv = Invoice(
        issuer_name="株式会社ＡＢＣ",
        registration_number="T1234567890123",
        issue_date=date(2024, 4, 1),
        due_date=None,
        total_amount=1100,
        tax_lines=[TaxLine(rate=10, taxable_amount=1000, tax_amount=100)],
    )
    flat = flatten(inv)
    assert tuple(flat) == FIELDS
    assert flat["issuer_name"] == "株式会社ABC"
    assert flat["issue_date"] == "2024-04-01"
    assert flat["due_date"] is None
    assert flat["tax10_tax"] == 100 and flat["tax8_taxable"] is None
