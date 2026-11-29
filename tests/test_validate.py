from datetime import date

from invoice_pipeline.schema import Invoice, TaxLine
from invoice_pipeline.validate import validate

MASTER = {"T1234567890123": "株式会社ABC"}.get


def _inv(**overrides) -> Invoice:
    base = dict(
        issuer_name="株式会社ABC", registration_number="T1234567890123",
        issue_date=date(2024, 4, 1), due_date=date(2024, 4, 30), total_amount=1100,
        tax_lines=[TaxLine(rate=10, taxable_amount=1000, tax_amount=100)],
    )
    return Invoice(**{**base, **overrides})


def _rules(failures) -> list[str]:
    return [f.rule for f in failures]


def test_clean_invoice_passes():
    assert validate(_inv(), MASTER) == []


def test_registration_format():
    for bad in [None, "T123", "1234567890123", "T12345678901234", "TABCDEFGHIJKLM"]:
        assert "registration_format" in _rules(validate(_inv(registration_number=bad), MASTER))


def test_tax_sum_mismatch():
    assert _rules(validate(_inv(total_amount=1101), MASTER)) == ["tax_sum"]


def test_no_tax_lines_fails_tax_sum_without_raising():
    assert "tax_sum" in _rules(validate(_inv(tax_lines=[]), MASTER))


def test_due_before_issue_fails_and_missing_due_passes():
    assert _rules(validate(_inv(due_date=date(2024, 3, 31)), MASTER)) == ["due_date_order"]
    assert validate(_inv(due_date=None), MASTER) == []


def test_supplier_unknown_or_name_mismatch():
    assert _rules(validate(_inv(issuer_name="株式会社XYZ"), MASTER)) == ["supplier_match"]
    unknown = {"T1234567890123": None}.get
    assert _rules(validate(_inv(), unknown)) == ["supplier_match"]


def test_supplier_name_compared_after_normalization():
    assert validate(_inv(issuer_name="株式会社　ＡＢＣ"), MASTER) == []


def test_missing_registration_skips_lookup():
    calls = []
    failures = validate(_inv(registration_number=None), lambda r: calls.append(r))
    assert calls == []
    assert _rules(failures) == ["registration_format", "supplier_match"]
    assert failures[1].detail == "no registration number"
