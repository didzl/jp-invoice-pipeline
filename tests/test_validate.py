from datetime import date

import pytest

from invoice_pipeline.schema import Invoice, TaxLine
from invoice_pipeline.validate import Supplier, validate

MASTER = {"T1234567890123": Supplier("株式会社ABC")}.get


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


def _with_rounding(method):
    return {"T1234567890123": Supplier("株式会社ABC", method)}.get


def _one_line(taxable, tax):
    return _inv(total_amount=taxable + tax, tax_lines=[TaxLine(rate=10, taxable_amount=taxable, tax_amount=tax)])


@pytest.mark.parametrize("method, tax", [("floor", 12802), ("half_up", 12803), ("ceil", 12803)])
def test_tax_rounding_with_known_method_passes(method, tax):
    assert validate(_one_line(128027, tax), _with_rounding(method)) == []


@pytest.mark.parametrize("method, tax", [("floor", 12803), ("half_up", 12802), ("ceil", 12802)])
def test_tax_rounding_with_known_method_fails_off_by_one(method, tax):
    failures = validate(_one_line(128027, tax), _with_rounding(method))
    assert _rules(failures) == ["tax_rounding"]
    assert method in failures[0].detail


def test_half_up_rounds_exact_half_up():
    # 1005 x 10% = 100.5 -> 101 (四捨五入), not 100 as banker's rounding would give
    assert validate(_one_line(1005, 101), _with_rounding("half_up")) == []


def test_tax_rounding_unknown_method_allows_any_rounding_but_not_more():
    assert validate(_one_line(128027, 12802), MASTER) == []
    assert validate(_one_line(128027, 12803), MASTER) == []
    assert _rules(validate(_one_line(128027, 12804), MASTER)) == ["tax_rounding"]


def test_tax_rounding_checks_each_rate():
    inv = _inv(total_amount=1080 + 1100, tax_lines=[TaxLine(rate=8, taxable_amount=1000, tax_amount=80),
                                                     TaxLine(rate=10, taxable_amount=1000, tax_amount=99)])
    failures = validate(inv, _with_rounding("floor"))
    assert _rules(failures) == ["tax_sum", "tax_rounding"]
    assert failures[1].detail.startswith("10%")
