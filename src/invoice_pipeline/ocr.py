from typing import Protocol

import pytesseract
from PIL.Image import Image


class OcrEngine(Protocol):
    def image_to_text(self, image: Image) -> str: ...


class TesseractEngine:
    def __init__(self, lang: str = "jpn"):
        self.lang = lang

    def image_to_text(self, image: Image) -> str:
        return pytesseract.image_to_string(image, lang=self.lang)
