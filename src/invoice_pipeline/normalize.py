import re
import unicodedata

from invoice_pipeline.schema import Invoice

FIELDS: tuple[str, ...] = (
    "issuer_name",
    "registration_number",
    "issue_date",
    "due_date",
    "total_amount",
    "tax8_taxable",
    "tax8_tax",
    "tax10_taxable",
    "tax10_tax",
)


def normalize_text(s: str | None) -> str | None:
    if s is None:
        return None
    return re.sub(r"\s+", "", unicodedata.normalize("NFKC", s))


_MISSING = {"", "-", "ー", "―"}


def _registration(s: str | None) -> str | None:
    # The PDF prints "-" when there is no number; a model echoing it means "missing", same as None.
    n = normalize_text(s)
    return None if n is None or n in _MISSING else n


def parse_amount(s: str) -> int:
    digits = re.sub(r"[^0-9]", "", unicodedata.normalize("NFKC", s))
    if not digits:
        raise ValueError(f"no digits in amount: {s!r}")
    return int(digits)


def flatten(inv: Invoice) -> dict[str, str | int | None]:
    by_rate = {t.rate: t for t in inv.tax_lines}
    t8, t10 = by_rate.get(8), by_rate.get(10)
    return {
        "issuer_name": normalize_text(inv.issuer_name),
        "registration_number": _registration(inv.registration_number),
        "issue_date": inv.issue_date.isoformat(),
        "due_date": inv.due_date.isoformat() if inv.due_date else None,
        "total_amount": inv.total_amount,
        "tax8_taxable": t8.taxable_amount if t8 else None,
        "tax8_tax": t8.tax_amount if t8 else None,
        "tax10_taxable": t10.taxable_amount if t10 else None,
        "tax10_tax": t10.tax_amount if t10 else None,
    }
