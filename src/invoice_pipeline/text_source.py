from dataclasses import dataclass
from pathlib import Path
from typing import Literal

import pdfplumber
import pypdfium2 as pdfium

from invoice_pipeline.normalize import normalize_text
from invoice_pipeline.ocr import OcrEngine

# Below this many non-space chars the text layer is treated as absent (e.g. a scan with only a page number).
MIN_TEXT_CHARS = 30
OCR_DPI = 300


@dataclass
class TextResult:
    text: str
    source: Literal["text_layer", "ocr"]


def get_text(pdf: Path, ocr: OcrEngine) -> TextResult:
    with pdfplumber.open(pdf) as doc:
        text = "\n".join(page.extract_text() or "" for page in doc.pages)
    if len(normalize_text(text)) >= MIN_TEXT_CHARS:
        return TextResult(text=text, source="text_layer")
    pages = [p.render(scale=OCR_DPI / 72).to_pil() for p in pdfium.PdfDocument(pdf)]
    return TextResult(text="\n".join(ocr.image_to_text(img) for img in pages), source="ocr")
