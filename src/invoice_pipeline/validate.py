"""Deterministic rules that decide whether an extracted invoice can be registered or needs a human."""

import re
from collections.abc import Callable
from dataclasses import dataclass
from typing import NamedTuple

from invoice_pipeline.normalize import normalize_text
from invoice_pipeline.schema import Invoice

_REGISTRATION = re.compile(r"T\d{13}")


class Supplier(NamedTuple):
    name: str
    tax_rounding: str | None = None  # "floor" | "half_up" | "ceil"; None when the master does not say


# Tax for one rate is taxable x rate%, rounded once per rate by the issuer's own method (integer math, no floats).
_ROUNDING: dict[str, Callable[[int], int]] = {
    "floor": lambda x100: x100 // 100,
    "ceil": lambda x100: -(-x100 // 100),
    "half_up": lambda x100: (x100 + 50) // 100,  # 四捨五入: .5 goes up, unlike Python's round()
}


@dataclass(frozen=True)
class RuleFailure:
    rule: str
    detail: str


def validate(inv: Invoice, find_supplier: Callable[[str], Supplier | None]) -> list[RuleFailure]:
    """Return every failed rule, in a fixed order. An empty list means the invoice is clean."""
    failures = []
    reg = normalize_text(inv.registration_number)

    if not (reg and _REGISTRATION.fullmatch(reg)):
        failures.append(RuleFailure("registration_format", f"expected T + 13 digits, got {inv.registration_number!r}"))

    lines_total = sum(t.taxable_amount + t.tax_amount for t in inv.tax_lines)
    if lines_total != inv.total_amount:
        failures.append(RuleFailure("tax_sum", f"tax lines sum to {lines_total}, total is {inv.total_amount}"))

    if inv.due_date is not None and inv.due_date < inv.issue_date:
        failures.append(RuleFailure("due_date_order", f"due {inv.due_date} is before issue {inv.issue_date}"))

    supplier = find_supplier(reg) if reg else None
    if not reg:
        failures.append(RuleFailure("supplier_match", "no registration number"))
    elif supplier is None:
        failures.append(RuleFailure("supplier_match", f"{reg} is not in the supplier master"))
    elif normalize_text(supplier.name) != normalize_text(inv.issuer_name):
        failures.append(RuleFailure("supplier_match", f"master name {supplier.name!r} != {inv.issuer_name!r}"))

    method = supplier.tax_rounding if supplier else None
    for t in inv.tax_lines:
        x100 = t.taxable_amount * t.rate
        if method in _ROUNDING:
            if t.tax_amount != (expected := _ROUNDING[method](x100)):
                failures.append(RuleFailure("tax_rounding", f"{t.rate}%: tax {t.tax_amount}, expected {expected} ({method})"))
        elif not _ROUNDING["floor"](x100) <= t.tax_amount <= _ROUNDING["ceil"](x100):
            # Unknown method: any rounding of the exact tax is accepted, nothing further off.
            failures.append(RuleFailure("tax_rounding", f"{t.rate}%: tax {t.tax_amount} is not {t.taxable_amount} x {t.rate}% rounded"))

    return failures
