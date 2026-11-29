import json
from pathlib import Path

from invoice_pipeline.eval import __main__ as cli
from invoice_pipeline.eval.metrics import DocResult, render_markdown, summarize
from invoice_pipeline.extract import Extraction
from invoice_pipeline.normalize import FIELDS
from invoice_pipeline.schema import Invoice
from invoice_pipeline.synth.__main__ import main as synth_main
from invoice_pipeline.text_source import TextResult

TRUTH = {f: 1 for f in FIELDS}


def _doc(i, variant="digital", predicted=TRUTH, error=None):
    return DocResult(id=f"d{i}", variant=variant, model="m", mode="pipeline",
                     predicted=predicted, truth=TRUTH, cost_usd=0.01, latency_s=2.0, error=error)


def test_field_accuracy_and_exact_rate():
    s = summarize([_doc(1), _doc(2, predicted={**TRUTH, "total_amount": 2})])["m/pipeline/all"]
    assert s["field_accuracy"]["total_amount"] == 0.5
    assert s["field_accuracy"]["issuer_name"] == 1.0
    assert s["doc_exact_rate"] == 0.5
    assert s["n"] == 2


def test_error_doc_counts_all_fields_wrong():
    s = summarize([_doc(1, predicted=None, error="boom")])["m/pipeline/all"]
    assert all(v == 0.0 for v in s["field_accuracy"].values())
    assert s["error_count"] == 1


def test_split_by_variant():
    s = summarize([_doc(1, "digital"), _doc(2, "scanned", predicted=None, error="x")])
    assert s["m/pipeline/digital"]["doc_exact_rate"] == 1.0
    assert s["m/pipeline/scanned"]["doc_exact_rate"] == 0.0
    assert "| m/pipeline/digital |" in render_markdown(s)


def test_cli_with_fake_extractor(tmp_path, monkeypatch):
    data, out = tmp_path / "data", tmp_path / "reports"
    synth_main(["--n", "4", "--seed", "1", "--out", str(data)])

    def fake(pdf_or_text, client, model):
        inv = Invoice.model_validate_json(Path(pdf_or_text).with_suffix(".json").read_text(encoding="utf-8"))
        return Extraction(invoice=inv, input_tokens=1000, output_tokens=100, latency_s=0.1, model=model)

    monkeypatch.setattr(cli, "get_text", lambda pdf, ocr: TextResult(text=str(pdf), source="text_layer"))
    monkeypatch.setattr(cli, "extract_from_text", fake)
    monkeypatch.setattr(cli, "extract_from_pdf", fake)
    cli.main(["--data", str(data), "--models", "claude-haiku-5-5", "--modes", "pipeline", "native", "--out", str(out)])

    assert len(next(out.glob("*.jsonl")).read_text(encoding="utf-8").splitlines()) == 8
    md = next(out.glob("*.md")).read_text(encoding="utf-8")
    assert "1.00" in md
    report = json.loads(next(out.glob("*.json")).read_text(encoding="utf-8"))
    assert len(report["results"]) == 8
    assert report["summary"]["claude-haiku-5-5/native/all"]["doc_exact_rate"] == 1.0


def _row():
    return {"id": "d1", "variant": "scanned"}


def test_unexpected_error_is_recorded_not_raised(tmp_path, monkeypatch):
    def boom(pdf, ocr):
        raise RuntimeError("tesseract crashed")

    monkeypatch.setattr(cli, "get_text", boom)
    r = cli._run_one(tmp_path / "x.pdf", _row(), TRUTH, "claude-haiku-5-5", "pipeline", None, None)
    assert r.predicted is None
    assert "RuntimeError" in r.error


def test_unknown_model_rejected_before_any_call():
    import pytest

    with pytest.raises(SystemExit):
        cli.main(["--models", "claude-unknown"])


def test_pipeline_latency_includes_text_step(tmp_path, monkeypatch):
    import time

    def slow_text(pdf, ocr):
        time.sleep(0.05)
        return TextResult(text="t", source="ocr")

    inv = Invoice(issuer_name="A", registration_number=None, issue_date="2024-04-01", due_date=None,
                  total_amount=0, tax_lines=[])
    monkeypatch.setattr(cli, "get_text", slow_text)
    monkeypatch.setattr(cli, "extract_from_text",
                        lambda t, c, m: Extraction(invoice=inv, input_tokens=1, output_tokens=1, latency_s=0.0, model=m))
    r = cli._run_one(tmp_path / "x.pdf", _row(), TRUTH, "claude-haiku-5-5", "pipeline", None, None)
    assert r.latency_s >= 0.05
