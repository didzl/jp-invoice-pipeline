"""Evaluate extraction on a synthetic dataset.

uv run python -m invoice_pipeline.eval --data data/synth --models claude-haiku-5-5 claude-sonnet-5-5 --modes pipeline native
"""

import argparse
import json
import os
import time
from dataclasses import asdict
from datetime import datetime
from pathlib import Path

import anthropic

from invoice_pipeline.eval.metrics import DocResult, render_markdown, summarize
from invoice_pipeline.extract import extract_from_pdf, extract_from_text
from invoice_pipeline.normalize import flatten
from invoice_pipeline.ocr import TesseractEngine
from invoice_pipeline.pricing import PRICES, cost_usd
from invoice_pipeline.schema import Invoice
from invoice_pipeline.text_source import get_text


def _load_dotenv(path: Path = Path(".env")) -> None:
    # shortcut: minimal KEY=VALUE reader, no quoting rules; switch to python-dotenv if .env grows.
    if path.exists():
        for line in path.read_text(encoding="utf-8").splitlines():
            key, sep, value = line.partition("=")
            if sep and not key.strip().startswith("#") and value.strip():
                os.environ.setdefault(key.strip(), value.strip())


def _run_one(pdf: Path, row: dict, truth: dict, model: str, mode: str, client, ocr) -> DocResult:
    start = time.perf_counter()  # wall time includes text/OCR, so pipeline and native compare fairly
    try:
        if mode == "native":
            ex = extract_from_pdf(pdf, client, model)
        else:
            ex = extract_from_text(get_text(pdf, ocr).text, client, model)
        return DocResult(
            row["id"], row["variant"], model, mode, flatten(ex.invoice), truth,
            cost_usd(model, ex.input_tokens, ex.output_tokens), time.perf_counter() - start, None,
        )
    except Exception as e:  # noqa: BLE001 — one bad document must not lose a paid run; it scores zero on every field
        return DocResult(row["id"], row["variant"], model, mode, None, truth, 0.0, 0.0, f"{type(e).__name__}: {e}")


def main(argv: list[str] | None = None) -> None:
    ap = argparse.ArgumentParser()
    ap.add_argument("--data", type=Path, default=Path("data/synth"))
    ap.add_argument("--models", nargs="+", choices=list(PRICES), default=["claude-haiku-5-5"])
    ap.add_argument("--modes", nargs="+", choices=["pipeline", "native"], default=["pipeline", "native"])
    ap.add_argument("--limit", type=int, default=None)
    ap.add_argument("--out", type=Path, default=Path("reports"))
    args = ap.parse_args(argv)

    _load_dotenv()
    client, ocr = anthropic.Anthropic(), TesseractEngine()
    rows = [json.loads(l) for l in (args.data / "manifest.jsonl").read_text(encoding="utf-8").splitlines()]
    rows = rows[: args.limit]
    args.out.mkdir(parents=True, exist_ok=True)
    stamp = datetime.now().strftime("%Y%m%d-%H%M%S")
    results = []
    # Each result is appended as it lands, so a crash mid-run keeps every paid document.
    with (args.out / f"{stamp}.jsonl").open("a", encoding="utf-8") as log:
        for row in rows:
            pdf = args.data / f"{row['id']}.pdf"
            truth = flatten(Invoice.model_validate_json(pdf.with_suffix(".json").read_text(encoding="utf-8")))
            for model in args.models:
                for mode in args.modes:
                    r = _run_one(pdf, row, truth, model, mode, client, ocr)
                    results.append(r)
                    log.write(json.dumps(asdict(r), ensure_ascii=False) + "\n")
                    log.flush()
                    print(f"{row['id']} {model} {mode}: {'ERROR ' + r.error if r.error else 'ok'}", flush=True)

    summary = summarize(results)
    md = render_markdown(summary)
    (args.out / f"{stamp}.json").write_text(
        json.dumps({"results": [asdict(r) for r in results], "summary": summary}, ensure_ascii=False, indent=2),
        encoding="utf-8",
    )
    (args.out / f"{stamp}.md").write_text(md, encoding="utf-8")
    print(md)


if __name__ == "__main__":
    main()
