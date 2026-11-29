from collections import defaultdict
from dataclasses import dataclass
from statistics import mean
from typing import Literal

from invoice_pipeline.normalize import FIELDS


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


def _stats(docs: list[DocResult]) -> dict:
    ok = [d for d in docs if d.predicted is not None]
    # A failed document scores zero on every field instead of being dropped from the denominator.
    acc = {f: sum(d.predicted is not None and d.predicted[f] == d.truth[f] for d in docs) / len(docs) for f in FIELDS}
    return {
        "n": len(docs),
        "field_accuracy": acc,
        "doc_exact_rate": sum(d.predicted == d.truth for d in docs) / len(docs),
        "mean_cost_usd": mean(d.cost_usd for d in ok) if ok else 0.0,
        "mean_latency_s": mean(d.latency_s for d in ok) if ok else 0.0,
        "error_count": len(docs) - len(ok),
    }


def summarize(results: list[DocResult]) -> dict:
    groups: dict[str, list[DocResult]] = defaultdict(list)
    for r in results:
        groups[f"{r.model}/{r.mode}/{r.variant}"].append(r)
        groups[f"{r.model}/{r.mode}/all"].append(r)
    return {k: _stats(v) for k, v in sorted(groups.items())}


def render_markdown(summary: dict) -> str:
    lines = [
        "| group | n | doc exact | mean field acc | $/doc | s/doc | errors |",
        "|---|---|---|---|---|---|---|",
    ]
    for key, s in summary.items():
        lines.append(
            f"| {key} | {s['n']} | {s['doc_exact_rate']:.2f} | {mean(s['field_accuracy'].values()):.2f} "
            f"| {s['mean_cost_usd']:.5f} | {s['mean_latency_s']:.1f} | {s['error_count']} |"
        )
    lines += ["", "| group | " + " | ".join(FIELDS) + " |", "|---" * (len(FIELDS) + 1) + "|"]
    for key, s in summary.items():
        lines.append(f"| {key} | " + " | ".join(f"{s['field_accuracy'][f]:.2f}" for f in FIELDS) + " |")
    return "\n".join(lines) + "\n"
