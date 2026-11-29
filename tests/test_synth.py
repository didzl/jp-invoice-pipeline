import json
import random

import pdfplumber
import pypdfium2 as pdfium

from invoice_pipeline.normalize import normalize_text
from invoice_pipeline.schema import Invoice
from invoice_pipeline.synth import random_invoice, render_pdf, to_scanned
from invoice_pipeline.synth.__main__ import main


def _text(path) -> str:
    with pdfplumber.open(path) as pdf:
        return "".join(pg.extract_text() or "" for pg in pdf.pages)


def test_random_invoice_totals_consistent():
    for seed in range(20):
        inv = random_invoice(random.Random(seed))
        assert inv.total_amount == sum(t.taxable_amount + t.tax_amount for t in inv.tax_lines)
        assert all(t.tax_amount == t.taxable_amount * t.rate // 100 for t in inv.tax_lines)
        assert inv.due_date >= inv.issue_date


def test_render_digital_has_text_layer_and_embedded_font(tmp_path):
    inv = random_invoice(random.Random(2))
    p = tmp_path / "a.pdf"
    render_pdf(inv, "a", p)
    assert normalize_text(inv.issuer_name) in normalize_text(_text(p))
    assert b"FontFile2" in p.read_bytes()


def test_layout_c_has_two_pages(tmp_path):
    p = tmp_path / "c.pdf"
    render_pdf(random_invoice(random.Random(3)), "c", p)
    with pdfplumber.open(p) as pdf:
        assert len(pdf.pages) == 2


def test_scanned_has_no_text_layer(tmp_path):
    src, dst = tmp_path / "d.pdf", tmp_path / "s.pdf"
    render_pdf(random_invoice(random.Random(4)), "b", src)
    to_scanned(src, dst, random.Random(4))
    assert _text(dst).strip() == ""


def test_scanned_page_is_not_blank(tmp_path):
    src, dst = tmp_path / "d.pdf", tmp_path / "s.pdf"
    render_pdf(random_invoice(random.Random(5)), "a", src)
    to_scanned(src, dst, random.Random(5))
    img = pdfium.PdfDocument(dst)[0].render(scale=1).to_pil().convert("L")
    dark = sum(img.histogram()[:128])
    assert dark / (img.width * img.height) > 0.005


def test_cli_writes_manifest(tmp_path):
    main(["--n", "4", "--seed", "1", "--out", str(tmp_path)])
    assert len(list(tmp_path.glob("*.pdf"))) == 4
    jsons = list(tmp_path.glob("*.json"))
    assert len(jsons) == 4
    Invoice.model_validate_json(jsons[0].read_text(encoding="utf-8"))
    rows = [json.loads(l) for l in (tmp_path / "manifest.jsonl").read_text(encoding="utf-8").splitlines()]
    assert len(rows) == 4
    assert sum(r["variant"] == "scanned" for r in rows) == 2
    assert {r["layout"] for r in rows} == {"a", "b", "c"}
