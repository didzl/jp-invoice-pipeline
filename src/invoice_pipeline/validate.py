"""Deterministic rules that decide whether an extracted invoice can be registered or needs a human."""

import re
from collections.abc import Callable
from dataclasses import dataclass

from invoice_pipeline.normalize import normalize_text
from invoice_pipeline.schema import Invoice

_REGISTRATION = re.compile(r"T\d{13}")


@dataclass(frozen=True)
class RuleFailure:
    rule: str
    detail: str


def validate(inv: Invoice, find_supplier: Callable[[str], str | None]) -> list[RuleFailure]:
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

    if not reg:
        failures.append(RuleFailure("supplier_match", "no registration number"))
    else:
        master_name = find_supplier(reg)
        if master_name is None:
            failures.append(RuleFailure("supplier_match", f"{reg} is not in the supplier master"))
        elif normalize_text(master_name) != normalize_text(inv.issuer_name):
            failures.append(RuleFailure("supplier_match", f"master name {master_name!r} != {inv.issuer_name!r}"))

    return failures
