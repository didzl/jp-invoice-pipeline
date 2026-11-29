from dataclasses import dataclass
from pathlib import Path
from typing import Literal

import pdfplumber
import pypdfium2 as pdfium

from invoice_pipeline.normalize import normalize_text
from invoice_pipeline.ocr import OcrEngine

# Per page: below this many non-space chars the page's text layer is treated as absent
# (a scan stamped with a page number or scanner timestamp).
MIN_TEXT_CHARS = 30
OCR_DPI = 300


@dataclass
class TextResult:
    text: str
    source: Literal["text_layer", "ocr"]


def get_text(pdf: Path, ocr: OcrEngine) -> TextResult:
    with pdfplumber.open(pdf) as doc:
        layer = [page.extract_text() or "" for page in doc.pages]
    rendered = pdfium.PdfDocument(pdf)
    texts, used_ocr = [], False
    for i, text in enumerate(layer):
        if len(normalize_text(text)) >= MIN_TEXT_CHARS:
            texts.append(text)
        else:
            texts.append(ocr.image_to_text(rendered[i].render(scale=OCR_DPI / 72).to_pil()))
            used_ocr = True
    return TextResult(text="\n".join(texts), source="ocr" if used_ocr else "text_layer")
