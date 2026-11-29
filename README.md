# jp-invoice-pipeline

Extract structured data from Japanese invoice PDFs (請求書), digital or scanned, with Claude. Validate the result and register it in an ERP.

> Status: week 1 of 4 is done (extraction and evaluation). Validation rules, the queue worker, the mock ERP and the review UI come next. See the [design spec](docs/superpowers/specs/2026-11-29-jp-invoice-pipeline-design.md).

## How it works

```
PDF ──► text layer (pdfplumber) ──► Claude structured output ──► Invoice (Pydantic)
         └─ page has no text? ──► Tesseract OCR (jpn)
```

- **Extracted fields:** issuer, qualified-invoice registration number (`T` + 13 digits), issue date, due date, total amount, and the taxable amount and tax for each rate (8% and 10%).
- **Evaluation:** synthetic invoices come with their own ground truth, which gives per-field accuracy, document exact-match rate, cost per document and latency per document. Scores are reported separately for digital and scanned PDFs, and compared against sending the PDF to Claude directly ("native").

## First results (claude-haiku-5-5, 20 synthetic invoices)

| Mode | Variant | Doc exact | Field acc | $/doc | s/doc |
|---|---|---|---|---|---|
| native (PDF to Claude) | all | 1.00 | 1.00 | 0.00044 | 2.0 |
| pipeline (text/OCR to Claude) | digital | 1.00 | 1.00 | 0.00025 | 2.1 |
| pipeline (text/OCR to Claude) | scanned | 0.80 | 0.98 | 0.00037 | 6.2 |

Both pipeline misses were OCR kanji confusions in the issuer name (印刷 → 印届, 運輸 → 運輪). Amounts, dates and tax lines were always correct, including cases where OCR read a thousands comma as a period. With a sample this small, read the numbers as a smoke test, not a benchmark.

## Run it

Prerequisites: [uv](https://docs.astral.sh/uv/), and Tesseract 5 with `jpn` traineddata on `PATH` (needed for scanned PDFs only).

```bash
uv sync
uv run pytest -q                                   # no network, no API key needed
cp .env.example .env                               # then set ANTHROPIC_API_KEY
uv run python -m invoice_pipeline.synth --n 20 --seed 42 --out data/synth
uv run python -m invoice_pipeline.eval --data data/synth --models claude-haiku-5-5 --modes pipeline native
```

## License

MIT. The bundled IPAex Gothic font (`assets/fonts/`) is distributed under the IPA Font License.
