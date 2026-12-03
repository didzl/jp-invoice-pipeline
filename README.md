# jp-invoice-pipeline

[![CI](https://github.com/didzl/jp-invoice-pipeline/actions/workflows/ci.yml/badge.svg)](https://github.com/didzl/jp-invoice-pipeline/actions/workflows/ci.yml)

Extract structured data from Japanese invoice PDFs (請求書), digital or scanned, with Claude. Validate the result and register it in an ERP.

> Status: weeks 1–3 of 4 are done (extraction, evaluation, validation rules, queue worker, mock ERP, review UI, Docker Compose, CI). The model comparison and a demo video come next. See the [design spec](docs/superpowers/specs/2026-11-29-jp-invoice-pipeline-design.md).

## How it works

```
PDF ──► text layer (pdfplumber) ──► Claude structured output ──► Invoice (Pydantic)
         └─ page has no text? ──► Tesseract OCR (jpn)
```

Documents move through a PostgreSQL table used as a queue. Workers claim rows with `SELECT ... FOR UPDATE SKIP LOCKED`, so several can run side by side without taking the same document.

```
uploaded ──(A: extract with Claude)──► extracted ──(B: rules)──┬─► registered    (ERP accepted it)
                                                               └─► needs_review  (a rule failed)
any stage failing 3 times ──► failed      (retries after 10 s, then 60 s)
needs_review ──(a person approves)──► same rules again ──► registered, or still needs_review
needs_review ──(a person rejects)───► rejected
```

- **Two stages:** the paid extraction result is saved before the ERP is called, so an ERP outage retries only stage B and never pays for extraction twice.
- **Rules (deterministic):** registration number is `T` + 13 digits; per-rate amounts sum to the total; due date is not before issue date; the issuer matches the ERP supplier master.
- **Exactly-once registration:** the worker sends `Idempotency-Key: invoice-<sha256 of the PDF>`. If the ERP accepted an invoice but the worker crashed before saving that, the retry gets the same ERP id back instead of creating a duplicate.

- **Extracted fields:** issuer, qualified-invoice registration number (`T` + 13 digits), issue date, due date, total amount, and the taxable amount and tax for each rate (8% and 10%).
- **Evaluation:** synthetic invoices come with their own ground truth, which gives per-field accuracy, document exact-match rate, cost per document and latency per document. Scores are reported separately for digital and scanned PDFs, and compared against sending the PDF to Claude directly ("native").

## Review screen

`http://localhost:8000` lists every document with live status counts and takes PDF uploads. Opening a document shows the PDF next to the extracted fields and the rules that failed. A reviewer can:

- **fix fields and approve**: the corrected invoice goes through the same rules as the model's; it is registered only if they pass, otherwise the failures are shown again with the edits kept;
- **reject** with a note.

The model's original output is kept unchanged; the reviewer's version is stored next to it, so how often people had to correct the model can be measured. This is a local demo: there is no authentication.

## First results (claude-haiku-5-5, 20 synthetic invoices)

| Mode | Variant | Doc exact | Field acc | $/doc | s/doc |
|---|---|---|---|---|---|
| native (PDF to Claude) | all | 1.00 | 1.00 | 0.00044 | 2.0 |
| pipeline (text/OCR to Claude) | digital | 1.00 | 1.00 | 0.00025 | 2.1 |
| pipeline (text/OCR to Claude) | scanned | 0.80 | 0.98 | 0.00037 | 6.2 |

Both pipeline misses were OCR kanji confusions in the issuer name (印刷 → 印届, 運輸 → 運輪). Amounts, dates and tax lines were always correct, including cases where OCR read a thousands comma as a period. With a sample this small, read the numbers as a smoke test, not a benchmark.

## Pipeline run (claude-haiku-5-5, 10 synthetic invoices, half scanned)

| Status | Count | Why |
|---|---|---|
| registered | 9 | all rules passed; ERP ids `ERP-000001`–`ERP-000009` |
| needs_review | 1 | `supplier_match`: issuer deliberately left out of the supplier master |

About $0.003 in total. Uploading the same 10 PDFs again and rerunning the worker created no new rows and no new ERP invoices.

## Run everything with Docker

```powershell
Copy-Item .env.example .env          # then set ANTHROPIC_API_KEY
uv run python -m invoice_pipeline.synth --n 20 --seed 42 --out data/synth   # supplier master for the mock ERP
docker compose up --build
```

Then open `http://localhost:8000` and upload PDFs from `data/synth`. Compose runs `db` (PostgreSQL), `erp` (mock ERP), `worker` (restarts on failure) and `web`, all from one image.

## Run it without Docker

Prerequisites: [uv](https://docs.astral.sh/uv/), and Tesseract 5 with `jpn` traineddata on `PATH` (needed for scanned PDFs only).

```powershell
uv sync
uv run pytest -q                                   # no API key needed; DB tests skip without Postgres
Copy-Item .env.example .env                        # then set ANTHROPIC_API_KEY
uv run python -m invoice_pipeline.synth --n 20 --seed 42 --out data/synth
uv run python -m invoice_pipeline.eval --data data/synth --models claude-haiku-5-5 --modes pipeline native
```

The queue pipeline needs Postgres (here from Compose) and the mock ERP:

```powershell
docker compose up -d --wait db
$env:SUPPLIERS_PATH = "data/synth/suppliers.json"; uv run uvicorn mock_erp.app:app --port 8001   # second terminal
uv run python -m invoice_pipeline.ingest data/synth
uv run python -m invoice_pipeline.worker --once
uv run uvicorn invoice_pipeline.web.app:app --port 8000                                          # review screen
```

On macOS/Linux, set the variable with `SUPPLIERS_PATH=data/synth/suppliers.json uv run ...` instead.

If the ERP was down long enough for documents to end in `failed` after extraction, requeue them without paying for extraction again:

```sql
UPDATE documents SET status = 'extracted', attempts = 0, next_attempt_at = now()
WHERE status = 'failed' AND extraction IS NOT NULL;
```

## License

MIT. The bundled IPAex Gothic font (`assets/fonts/`) is distributed under the IPA Font License.
