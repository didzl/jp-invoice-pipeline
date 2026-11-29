import base64
import time
from dataclasses import dataclass
from pathlib import Path

import anthropic
import pydantic

from invoice_pipeline.schema import Invoice

MAX_TOKENS = 4096
SYSTEM = """You extract fields from Japanese invoices (請求書) into the given JSON schema.
- issuer_name is the company that issued the invoice (発行元), never the addressee marked 御中.
- Dates must be ISO YYYY-MM-DD. Convert Japanese era dates: 令和N年 = year 2018+N.
- Amounts are integer yen without separators. OCR may show a thousands comma as a period (417.037 means 417037).
- tax_lines has one entry per tax rate (8 or 10) shown on the invoice.
- Use null for a field that is not on the invoice. Do not guess."""


class ExtractionError(Exception):
    pass


@dataclass
class Extraction:
    invoice: Invoice
    input_tokens: int
    output_tokens: int
    latency_s: float
    model: str


def _run(client: anthropic.Anthropic, model: str, content: list[dict]) -> Extraction:
    start = time.perf_counter()
    try:
        resp = client.messages.parse(
            model=model,
            max_tokens=MAX_TOKENS,
            system=SYSTEM,
            messages=[{"role": "user", "content": content}],
            output_format=Invoice,
        )
    except pydantic.ValidationError as e:
        raise ExtractionError(f"output failed schema validation: {e}") from e
    latency = time.perf_counter() - start
    if resp.stop_reason != "end_turn" or resp.parsed_output is None:
        raise ExtractionError(f"no usable output (stop_reason={resp.stop_reason})")
    return Extraction(
        invoice=resp.parsed_output,
        input_tokens=resp.usage.input_tokens,
        output_tokens=resp.usage.output_tokens,
        latency_s=latency,
        model=model,
    )


def extract_from_text(text: str, client: anthropic.Anthropic, model: str) -> Extraction:
    return _run(client, model, [{"type": "text", "text": f"Invoice text:\n\n{text}"}])


def extract_from_pdf(pdf: Path, client: anthropic.Anthropic, model: str) -> Extraction:
    """Baseline: send the PDF itself and let Claude read it, skipping our text/OCR step."""
    data = base64.standard_b64encode(pdf.read_bytes()).decode("ascii")
    return _run(client, model, [
        {"type": "document", "source": {"type": "base64", "media_type": "application/pdf", "data": data}},
        {"type": "text", "text": "Extract the invoice fields from this PDF."},
    ])
