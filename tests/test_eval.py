import json
from pathlib import Path

from invoice_pipeline.eval import __main__ as cli
from invoice_pipeline.eval.metrics import DocResult, render_markdown, summarize, unflatten
from invoice_pipeline.extract import Extraction
from invoice_pipeline.normalize import FIELDS, flatten
from invoice_pipeline.schema import Invoice
from invoice_pipeline.synth.__main__ import main as synth_main
from invoice_pipeline.text_source import TextResult
from invoice_pipeline.validate import Supplier

REG = "T1234567890123"
TRUTH = flatten(Invoice(issuer_name="株式会社テスト", registration_number=REG, issue_date="2024-04-01",
                        due_date="2024-04-30", total_amount=1100,
                        tax_lines=[{"rate": 10, "taxable_amount": 1000, "tax_amount": 100}]))
MASTER = {REG: Supplier("株式会社テスト", "floor")}.get


def _doc(i, variant="digital", predicted=TRUTH, error=None):
    return DocResult(id=f"d{i}", variant=variant, model="m", mode="pipeline",
                     predicted=predicted, truth=TRUTH, cost_usd=0.01, latency_s=2.0, error=error)


def test_field_accuracy_and_exact_rate():
    s = summarize([_doc(1), _doc(2, predicted={**TRUTH, "total_amount": 2})], MASTER)["m/pipeline/all"]
    assert s["field_accuracy"]["total_amount"] == 0.5
    assert s["field_accuracy"]["issuer_name"] == 1.0
    assert s["doc_exact_rate"] == 0.5
    assert s["n"] == 2


def test_error_doc_counts_all_fields_wrong():
    s = summarize([_doc(1, predicted=None, error="boom")], MASTER)["m/pipeline/all"]
    assert all(v == 0.0 for v in s["field_accuracy"].values())
    assert s["error_count"] == 1


def test_split_by_variant():
    s = summarize([_doc(1, "digital"), _doc(2, "scanned", predicted=None, error="x")], MASTER)
    assert s["m/pipeline/digital"]["doc_exact_rate"] == 1.0
    assert s["m/pipeline/scanned"]["doc_exact_rate"] == 0.0
    assert "| m/pipeline/digital |" in render_markdown(s)


def test_unflatten_round_trips():
    assert flatten(unflatten(TRUTH)) == TRUTH


def test_routing_catch_and_escaped():
    caught = {**TRUTH, "registration_number": "イ1234567890123"}  # wrong and fails registration_format
    escaped = {**TRUTH, "due_date": "2024-05-31"}  # wrong but every rule passes
    s = summarize([_doc(1), _doc(2, predicted=caught), _doc(3, predicted=escaped),
                   _doc(4, predicted=None, error="x")], MASTER)["m/pipeline/all"]
    assert s["routed_rate"] == 1 / 3  # over the 3 documents that extracted
    assert s["catch_rate"] == 0.5
    assert s["escaped"] == 1


def test_correct_doc_can_still_route_and_catch_is_none_without_misses():
    # Truth itself fails supplier_match when the issuer is not in the master.
    s = summarize([_doc(1)], lambda reg: None)["m/pipeline/all"]
    assert s["routed_rate"] == 1.0
    assert s["catch_rate"] is None
    assert s["escaped"] == 0
    assert "| - |" in render_markdown({"g": s})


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
    assert report["summary"]["claude-haiku-5-5/native/all"]["escaped"] == 0


def test_rescore_reads_saved_report_without_api(tmp_path, monkeypatch):
    data, out = tmp_path / "data", tmp_path / "reports"
    synth_main(["--n", "2", "--seed", "1", "--out", str(data)])
    truth = flatten(Invoice.model_validate_json((data / "inv-0000.json").read_text(encoding="utf-8")))
    wrong = {**truth, "registration_number": "X"}
    saved = tmp_path / "old.json"
    saved.write_text(json.dumps({"results": [
        {"id": "inv-0000", "variant": "digital", "model": "m", "mode": "pipeline", "predicted": wrong,
         "truth": truth, "cost_usd": 0.0, "latency_s": 1.0, "error": None}]}), encoding="utf-8")
    monkeypatch.setattr(cli.anthropic, "Anthropic", lambda: (_ for _ in ()).throw(AssertionError("API used")))

    cli.main(["--rescore", str(saved), "--data", str(data), "--out", str(out)])

    report = json.loads(next(out.glob("*.json")).read_text(encoding="utf-8"))
    assert report["summary"]["m/pipeline/all"]["catch_rate"] == 1.0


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


def test_rescore_rejects_report_from_another_dataset(tmp_path):
    import pytest

    data = tmp_path / "data"
    synth_main(["--n", "1", "--seed", "1", "--out", str(data)])
    saved = tmp_path / "old.json"
    saved.write_text(json.dumps({"results": [
        {"id": "inv-9999", "variant": "digital", "model": "m", "mode": "pipeline", "predicted": None,
         "truth": TRUTH, "cost_usd": 0.0, "latency_s": 0.0, "error": "x"}]}), encoding="utf-8")
    with pytest.raises(SystemExit):
        cli.main(["--rescore", str(saved), "--data", str(data), "--out", str(tmp_path / "r")])


def test_missing_supplier_master_fails_before_any_call(tmp_path):
    import pytest

    with pytest.raises(SystemExit):
        cli.main(["--data", str(tmp_path), "--out", str(tmp_path / "r")])
