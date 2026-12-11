from collections import defaultdict
from collections.abc import Callable
from dataclasses import dataclass
from statistics import mean
from typing import Literal

from invoice_pipeline.normalize import FIELDS
from invoice_pipeline.schema import Invoice
from invoice_pipeline.validate import Supplier, validate

FindSupplier = Callable[[str], Supplier | None]


@dataclass
class DocResult:
    id: str
    variant: str
    model: str
    mode: Literal["pipeline", "native"]
    predicted: dict | None
    truth: dict
    cost_usd: float
    latency_s: float
    error: str | None


def unflatten(flat: dict) -> Invoice:
    """Rebuild the invoice from a flattened prediction so the rules can run on saved results."""
    # shortcut: flatten keeps one tax line per rate, so a model that splits one rate into two lines is judged
    # on the last line only; store the raw invoice in DocResult if that ever shows up in real outputs.
    lines = [{"rate": r, "taxable_amount": flat[f"tax{r}_taxable"], "tax_amount": flat[f"tax{r}_tax"]}
             for r in (8, 10) if flat[f"tax{r}_taxable"] is not None]
    return Invoice(**{k: flat[k] for k in FIELDS if not k.startswith("tax")}, tax_lines=lines)


def _stats(docs: list[DocResult], find_supplier: FindSupplier) -> dict:
    ok = [d for d in docs if d.predicted is not None]
    # Rule metrics cover extracted documents only: a failed extraction goes to `failed`, not review or the ERP.
    routed = [bool(validate(unflatten(d.predicted), find_supplier)) for d in ok]
    wrong = [r for d, r in zip(ok, routed) if d.predicted != d.truth]
    # A failed document scores zero on every field instead of being dropped from the denominator.
    acc = {f: sum(d.predicted is not None and d.predicted[f] == d.truth[f] for d in docs) / len(docs) for f in FIELDS}
    return {
        "n": len(docs),
        "field_accuracy": acc,
        "doc_exact_rate": sum(d.predicted == d.truth for d in docs) / len(docs),
        "mean_cost_usd": mean(d.cost_usd for d in ok) if ok else 0.0,
        "mean_latency_s": mean(d.latency_s for d in ok) if ok else 0.0,
        "error_count": len(docs) - len(ok),
        "routed_rate": sum(routed) / len(ok) if ok else 0.0,
        "catch_rate": sum(wrong) / len(wrong) if wrong else None,
        "escaped": wrong.count(False),
    }


def summarize(results: list[DocResult], find_supplier: FindSupplier) -> dict:
    groups: dict[str, list[DocResult]] = defaultdict(list)
    for r in results:
        groups[f"{r.model}/{r.mode}/{r.variant}"].append(r)
        groups[f"{r.model}/{r.mode}/all"].append(r)
    return {k: _stats(v, find_supplier) for k, v in sorted(groups.items())}


def render_markdown(summary: dict) -> str:
    lines = [
        "| group | n | doc exact | mean field acc | $/doc | s/doc | errors | routed | catch | escaped |",
        "|---|---|---|---|---|---|---|---|---|---|",
    ]
    for key, s in summary.items():
        catch = "-" if s["catch_rate"] is None else f"{s['catch_rate']:.2f}"
        lines.append(
            f"| {key} | {s['n']} | {s['doc_exact_rate']:.2f} | {mean(s['field_accuracy'].values()):.2f} "
            f"| {s['mean_cost_usd']:.5f} | {s['mean_latency_s']:.1f} | {s['error_count']} "
            f"| {s['routed_rate']:.2f} | {catch} | {s['escaped']} |"
        )
    lines += ["", "| group | " + " | ".join(FIELDS) + " |", "|---" * (len(FIELDS) + 1) + "|"]
    for key, s in summary.items():
        lines.append(f"| {key} | " + " | ".join(f"{s['field_accuracy'][f]:.2f}" for f in FIELDS) + " |")
    return "\n".join(lines) + "\n"
