import random
import shutil

import pytest
from reportlab.pdfgen.canvas import Canvas

from invoice_pipeline.normalize import normalize_text
from invoice_pipeline.ocr import TesseractEngine
from invoice_pipeline.synth import random_invoice, render_pdf, to_scanned
from invoice_pipeline.text_source import get_text


class FakeOcr:
    def __init__(self):
        self.calls = 0

    def image_to_text(self, image) -> str:
        self.calls += 1
        return "OCR"


def test_digital_uses_text_layer(tmp_path):
    p = tmp_path / "d.pdf"
    render_pdf(random_invoice(random.Random(1)), "a", p)
    ocr = FakeOcr()
    res = get_text(p, ocr)
    assert res.source == "text_layer"
    assert ocr.calls == 0
    assert "請求書" in res.text


def test_scanned_uses_ocr(tmp_path):
    d, s = tmp_path / "d.pdf", tmp_path / "s.pdf"
    render_pdf(random_invoice(random.Random(2)), "a", d)
    to_scanned(d, s, random.Random(2))
    res = get_text(s, FakeOcr())
    assert res.source == "ocr"
    assert res.text == "OCR"


def test_short_text_layer_falls_back_to_ocr(tmp_path):
    p = tmp_path / "pageno.pdf"
    c = Canvas(str(p))
    c.drawString(300, 30, "1/1")
    c.save()
    assert get_text(p, FakeOcr()).source == "ocr"


def test_threshold_is_per_page(tmp_path):
    # Two scanned pages each stamped with 25 chars of text layer: 50 in total, but every page is a scan.
    p = tmp_path / "stamped.pdf"
    c = Canvas(str(p))
    for _ in range(2):
        c.drawString(30, 800, "SCANNED 2026-11-29 12:00 X")
        c.showPage()
    c.save()
    ocr = FakeOcr()
    res = get_text(p, ocr)
    assert res.source == "ocr"
    assert ocr.calls == 2


def test_multipage_text_in_order(tmp_path):
    inv = random_invoice(random.Random(3))
    p = tmp_path / "c.pdf"
    render_pdf(inv, "c", p)
    text = normalize_text(get_text(p, FakeOcr()).text)
    assert text.index(normalize_text(inv.issuer_name)) < text.index("%対象")


@pytest.mark.skipif(shutil.which("tesseract") is None, reason="tesseract not installed")
def test_tesseract_reads_scanned_total(tmp_path):
    inv = random_invoice(random.Random(4))
    d, s = tmp_path / "d.pdf", tmp_path / "s.pdf"
    render_pdf(inv, "a", d)
    to_scanned(d, s, random.Random(4))
    res = get_text(s, TesseractEngine())
    assert res.source == "ocr"
    # Tesseract often reads the thousands comma as a period ("417.037"); the LLM step must fix that, not OCR.
    digits = normalize_text(res.text).replace(",", "").replace(".", "")
    assert str(inv.total_amount) in digits
