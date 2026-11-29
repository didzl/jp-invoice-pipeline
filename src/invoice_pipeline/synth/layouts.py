from datetime import date
from pathlib import Path

from reportlab.lib.pagesizes import A4
from reportlab.pdfbase import pdfmetrics
from reportlab.pdfbase.ttfonts import TTFont
from reportlab.pdfgen.canvas import Canvas

from invoice_pipeline.schema import Invoice

LAYOUTS = ("a", "b", "c")
FONT = "IPAexGothic"
# Embedded TrueType font: non-embedded CID fonts render as tofu in pdfium on Linux CI/Docker.
_FONT_PATH = Path(__file__).resolve().parents[3] / "assets" / "fonts" / "ipaexg.ttf"
_FULLWIDTH = str.maketrans("0123456789,", "０１２３４５６７８９，")


def _register_font() -> None:
    if FONT not in pdfmetrics.getRegisteredFontNames():
        pdfmetrics.registerFont(TTFont(FONT, str(_FONT_PATH)))


def _amount(n: int, layout: str) -> str:
    if layout == "b":
        return f"{n:,}".translate(_FULLWIDTH) + "円"
    if layout == "c":
        return f"¥{n:,}"
    return f"{n:,}"


def _date(d: date | None, layout: str) -> str:
    if d is None:
        return "-"
    if layout == "b":
        return f"{d.year}年{d.month}月{d.day}日"
    if layout == "c":
        return f"令和{d.year - 2018}年{d.month}月{d.day}日"
    return d.strftime("%Y/%m/%d")


def render_pdf(inv: Invoice, layout: str, path: Path) -> None:
    if layout not in LAYOUTS:
        raise ValueError(f"unknown layout: {layout}")
    _register_font()
    c = Canvas(str(path), pagesize=A4)
    _, h = A4
    c.setFont(FONT, 20)
    c.drawString(250, h - 70, "請求書")
    c.setFont(FONT, 11)
    # Recipient is a distractor: the extractor must pick the issuer, not the addressee.
    c.drawString(50, h - 120, "株式会社サンプル商事 御中")
    y = h - 120
    for label, value in [
        ("発行元", inv.issuer_name),
        ("登録番号", inv.registration_number or "-"),
        ("発行日", _date(inv.issue_date, layout)),
        ("お支払期限", _date(inv.due_date, layout)),
    ]:
        c.drawString(330, y, f"{label}：{value}")
        y -= 20
    c.setFont(FONT, 14)
    c.drawString(50, h - 230, f"ご請求金額（税込）　{_amount(inv.total_amount, layout)}")
    if layout == "c":
        c.setFont(FONT, 9)
        c.drawString(50, 40, "1/2")
        c.showPage()
        y = h - 80
    else:
        y = h - 290
    c.setFont(FONT, 11)
    c.drawString(50, y, "税率区分　　　対象金額（税抜）　　消費税")
    for t in inv.tax_lines:
        y -= 22
        mark = "※軽減税率" if t.rate == 8 else ""
        c.drawString(50, y, f"{t.rate}%対象{mark}　　{_amount(t.taxable_amount, layout)}　　{_amount(t.tax_amount, layout)}")
    c.showPage()
    c.save()
