import random
from pathlib import Path

import pypdfium2 as pdfium
from PIL import Image

DPI = 200


def to_scanned(src: Path, dst: Path, rng: random.Random) -> None:
    pages = []
    for page in pdfium.PdfDocument(src):
        img = page.render(scale=DPI / 72).to_pil().convert("L")
        img = img.rotate(rng.uniform(-1.5, 1.5), expand=True, fillcolor=255)
        noise = Image.effect_noise(img.size, 40).point(lambda p: 255 if p > 128 else 0)
        pages.append(Image.blend(img, noise, 0.08))
    pages[0].save(dst, "PDF", save_all=True, append_images=pages[1:], resolution=DPI)
