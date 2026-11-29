# Week 1: Extraction and Evaluation Implementation Plan

> **For agentic workers:** REQUIRED SUB-SKILL: Use superpowers:subagent-driven-development (recommended) or superpowers:executing-plans to implement this plan task-by-task. Steps use checkbox (`- [ ]`) syntax for tracking.

**Goal:** Generate labeled synthetic Japanese invoices, extract their fields with text-layer/OCR + Claude, and measure accuracy, cost and latency with one command.

**Architecture:** A `src/` layout Python package `invoice_pipeline`. `synth` renders invoices to PDF with ground-truth JSON. `text_source` reads the PDF text layer or falls back to OCR. `extract` sends text (or, for the baseline, the raw PDF) to Claude with a forced tool whose input schema is the Pydantic `Invoice` model. `eval` runs a dataset through an extractor and reports metrics.

**Tech Stack:** Python 3.12, uv, Pydantic v2, anthropic SDK, reportlab, pdfplumber, pypdfium2, Pillow, pytesseract (Tesseract 5 with `jpn`), Faker (`ja_JP`), pytest.

**Spec:** `docs/superpowers/specs/2026-11-29-jp-invoice-pipeline-design.md`

## Global Constraints

- Project root: `C:\Users\HanPC\claude\jp-invoice-pipeline`. Code, comments, commit messages in English. Conventional Commits.
- Commit at the end of each task once its tests pass (user-approved). Never push, add a remote, or create a GitHub repo without asking the user first.
- Every commit message ends with `Co-Authored-By: Claude Opus 5.5 <noreply@anthropic.com>`.
- Models: `claude-sonnet-5-5`, `claude-haiku-5-5`. Default `claude-haiku-5-5`.
- Tax rates are exactly 8 and 10. Amounts are integer yen.
- Registration number shape: `T` + 13 digits. Not enforced in the schema (rules are week 2); stored as extracted.
- Tests never call the real API. `ANTHROPIC_API_KEY` only in `.env`; commit `.env.example` only.
- Local prerequisite: Tesseract 5 with `jpn` traineddata on PATH (Windows: UB Mannheim installer). OCR tests skip when it is missing.

## Review Focus

1. Scanned PDF that still carries a few stray text-layer chars (e.g. a page number) → must still go to OCR. Pinned in Task 3 (`test_short_text_layer_falls_back_to_ocr`).
2. Claude returns no `tool_use` block or input that fails `Invoice` validation → `ExtractionError`, and eval scores the document as all-fields-wrong instead of crashing. Pinned in Task 4 and Task 5.
3. Full-width digits, `¥`, `円`, commas in amounts → normalized to int before comparison. Pinned in Task 1.
4. Japanese era dates (令和6年4月1日) in a layout → extractor must emit ISO dates; ground truth is ISO. Pinned in Task 2 (layout C) and Task 4 (prompt test).
5. Multi-page PDF → text from all pages concatenated in order. Pinned in Task 3.

---

### Task 1: Scaffold, schema, normalization

**Files:**
- Create: `pyproject.toml`, `.gitignore` (`.env`, `.venv/`, `data/`, `reports/`, `__pycache__/`), `.env.example` (`ANTHROPIC_API_KEY=`), `LICENSE` (MIT, holder "Dongheon Han", 2026)
- Create: `src/invoice_pipeline/__init__.py`, `src/invoice_pipeline/schema.py`, `src/invoice_pipeline/normalize.py`
- Test: `tests/test_normalize.py`

**Interfaces:**
- Produces:
  - `class TaxLine(BaseModel)`: `rate: Literal[8, 10]`, `taxable_amount: int`, `tax_amount: int`
  - `class Invoice(BaseModel)`: `issuer_name: str`, `registration_number: str | None`, `issue_date: date`, `due_date: date | None`, `total_amount: int`, `tax_lines: list[TaxLine]`
  - `normalize_text(s: str | None) -> str | None` — NFKC, strip all whitespace
  - `parse_amount(s: str) -> int` — accepts `"¥1,100"`, `"１，１００円"`, `"1100"`
  - `FIELDS: tuple[str, ...]` = `("issuer_name", "registration_number", "issue_date", "due_date", "total_amount", "tax8_taxable", "tax8_tax", "tax10_taxable", "tax10_tax")`
  - `flatten(inv: Invoice) -> dict[str, str | int | None]` — keys exactly `FIELDS`; dates as ISO strings; missing rate → `None`; text via `normalize_text`

- [ ] **Step 1:** `git init`, `uv init --package --name invoice-pipeline --python 3.12`, `uv add pydantic anthropic reportlab pdfplumber pypdfium2 pillow pytesseract faker`, `uv add --dev pytest`. Write `.gitignore`, `.env.example`, `LICENSE`.
- [ ] **Step 2: Write failing tests** in `tests/test_normalize.py`:

```python
def test_parse_amount_variants():
    assert parse_amount("¥1,100") == 1100
    assert parse_amount("１，１００円") == 1100
    assert parse_amount("1100") == 1100

def test_normalize_text_fullwidth_and_spaces():
    assert normalize_text("株式会社　ＡＢＣ ") == "株式会社ABC"

def test_flatten_keys_and_missing_rate():
    inv = Invoice(issuer_name="株式会社ＡＢＣ", registration_number="T1234567890123",
                  issue_date=date(2024, 4, 1), due_date=None, total_amount=1100,
                  tax_lines=[TaxLine(rate=10, taxable_amount=1000, tax_amount=100)])
    flat = flatten(inv)
    assert tuple(flat) == FIELDS
    assert flat["issuer_name"] == "株式会社ABC"
    assert flat["issue_date"] == "2024-04-01"
    assert flat["tax10_tax"] == 100 and flat["tax8_taxable"] is None
```

- [ ] **Step 3:** Run `uv run pytest tests/test_normalize.py -v` → FAIL (import error).
- [ ] **Step 4:** Implement `schema.py` and `normalize.py` per Interfaces.
- [ ] **Step 5:** Run again → 3 PASS.
- [ ] **Step 6:** Commit `chore: scaffold project with invoice schema and normalization`.

### Task 2: Synthetic invoice generator

**Files:**
- Create: `src/invoice_pipeline/synth/__init__.py`, `synth/generate.py`, `synth/layouts.py`, `synth/scan.py`, `synth/__main__.py`
- Test: `tests/test_synth.py`

**Interfaces:**
- Consumes: `Invoice`, `TaxLine` (Task 1)
- Produces:
  - `LAYOUTS = ("a", "b", "c")` — a: table style, half-width digits; b: full-width digits with `円`; c: Japanese era dates (令和) and `¥`
  - `random_invoice(rng: random.Random) -> Invoice` — Faker `ja_JP` issuer; 1 or 2 tax lines (10% only, 8% only, or both, equal odds); `tax_amount = taxable_amount * rate // 100`; `total_amount = sum(taxable + tax)`; due date 14–60 days after issue; registration number `T` + 13 digits, `None` in 10% of cases
  - `render_pdf(inv: Invoice, layout: str, path: Path) -> None` — reportlab `TTFont` embedding `assets/fonts/NotoSansJP-Regular.ttf` (SIL OFL; commit it with `assets/fonts/OFL.txt`). Embedding is required: a non-embedded CID font renders as blank boxes in pypdfium2 on Linux CI/Docker. Downloading the font needs the user's approval at execution time. Layout `c` renders a 2-page PDF with the tax table on page 2
  - `to_scanned(src: Path, dst: Path, rng: random.Random) -> None` — pypdfium2 render at 200 dpi, rotate ±1.5°, Gaussian noise, save as image-only PDF via Pillow
  - CLI: `uv run python -m invoice_pipeline.synth --n 60 --seed 42 --out data/synth` writes `{id}.pdf` + `{id}.json` (ground truth `Invoice.model_dump_json()`) + `manifest.jsonl` lines `{"id", "layout", "variant": "digital"|"scanned"}`; half digital, half scanned, layouts round-robin

- [ ] **Step 1: Write failing tests:**

```python
def test_random_invoice_totals_consistent():
    inv = random_invoice(random.Random(1))
    assert inv.total_amount == sum(t.taxable_amount + t.tax_amount for t in inv.tax_lines)

def test_render_digital_has_text_layer(tmp_path):
    inv = random_invoice(random.Random(2)); p = tmp_path / "a.pdf"
    render_pdf(inv, "a", p)
    text = "".join(pg.extract_text() or "" for pg in pdfplumber.open(p).pages)
    assert normalize_text(inv.issuer_name) in normalize_text(text)

def test_layout_c_has_two_pages(tmp_path): ...  # len(pages) == 2

def test_scanned_has_no_text_layer(tmp_path): ...  # extracted text stripped == ""
def test_scanned_page_is_not_blank(tmp_path): ...  # >2% of grayscale pixels < 128 (glyphs actually rendered)

def test_cli_writes_manifest(tmp_path): ...  # --n 4 → 4 pdf, 4 json, 4 manifest lines, 2 scanned
```

- [ ] **Step 2:** Run `uv run pytest tests/test_synth.py -v` → FAIL.
- [ ] **Step 3:** Implement per Interfaces.
- [ ] **Step 4:** Run → 6 PASS. Open one PDF of each layout and one scanned file by hand and confirm it looks like an invoice.
- [ ] **Step 5:** Commit `feat: add synthetic Japanese invoice generator`.

### Task 3: Text source with OCR fallback

**Files:**
- Create: `src/invoice_pipeline/ocr.py`, `src/invoice_pipeline/text_source.py`
- Test: `tests/test_text_source.py`

**Interfaces:**
- Consumes: `render_pdf`, `to_scanned`, `random_invoice` (Task 2) in tests only
- Produces:
  - `class OcrEngine(Protocol)`: `def image_to_text(self, image: PIL.Image.Image) -> str`
  - `class TesseractEngine`: `lang="jpn"`, uses `pytesseract.image_to_string`
  - `MIN_TEXT_CHARS = 30`
  - `@dataclass TextResult`: `text: str`, `source: Literal["text_layer", "ocr"]`
  - `get_text(pdf: Path, ocr: OcrEngine) -> TextResult` — all pages joined with `"\n"`; if `len(normalize_text(text)) < MIN_TEXT_CHARS` → render pages at 300 dpi with pypdfium2 and OCR each

- [ ] **Step 1: Write failing tests** (use a `FakeOcr` returning `"OCR"` for unit tests):

```python
def test_digital_uses_text_layer(tmp_path): ...  # source == "text_layer"
def test_scanned_uses_ocr(tmp_path): ...  # source == "ocr", text == "OCR"
def test_short_text_layer_falls_back_to_ocr(tmp_path): ...  # PDF with only "1/1" → source == "ocr"
def test_multipage_text_in_order(tmp_path): ...  # layout c: issuer appears before "10%" line
@pytest.mark.skipif(shutil.which("tesseract") is None, reason="tesseract not installed")
def test_tesseract_reads_scanned_total(tmp_path): ...  # parse digits of total_amount appear in normalized OCR text
```

- [ ] **Step 2:** Run `uv run pytest tests/test_text_source.py -v` → FAIL.
- [ ] **Step 3:** Implement per Interfaces.
- [ ] **Step 4:** Run → 4 PASS + Tesseract test PASS (or SKIP if not installed; install it before Task 5's live run).
- [ ] **Step 5:** Commit `feat: read PDF text layer with Tesseract OCR fallback`.

### Task 4: Claude extraction (text path and native-PDF baseline)

**Files:**
- Create: `src/invoice_pipeline/extract.py`
- Create: `tests/fixtures/claude_tool_use.json` (one recorded Messages API response with a valid `tool_use` block)
- Test: `tests/test_extract.py`

**Interfaces:**
- Consumes: `Invoice` (Task 1), `TextResult` (Task 3)
- Produces:
  - `class ExtractionError(Exception)`
  - `@dataclass Extraction`: `invoice: Invoice`, `input_tokens: int`, `output_tokens: int`, `latency_s: float`, `model: str`
  - `extract_from_text(text: str, client: anthropic.Anthropic, model: str) -> Extraction`
  - `extract_from_pdf(pdf: Path, client: anthropic.Anthropic, model: str) -> Extraction` — sends the PDF as a base64 `document` content block (baseline)
  - Both use one forced tool `record_invoice` (`tool_choice={"type": "tool", "name": "record_invoice"}`) with `input_schema=Invoice.model_json_schema()`; system prompt states: dates as ISO `YYYY-MM-DD` (convert 和暦), amounts as integer yen, `null` for missing fields
  - Raises `ExtractionError` when no `tool_use` block or `Invoice.model_validate` fails

- [ ] **Step 1: Write failing tests** with a fake client whose `messages.create(**kw)` records `kw` and returns the fixture:

```python
def test_extract_from_text_parses_tool_use(): ...  # returns Extraction with Invoice, tokens from usage
def test_request_forces_tool_and_mentions_iso(): ...  # kw["tool_choice"]["name"] == "record_invoice"; "YYYY-MM-DD" in kw["system"]
def test_missing_tool_use_raises(): ...  # fixture with text-only content → ExtractionError
def test_invalid_tool_input_raises(): ...  # tax rate 5 → ExtractionError
def test_extract_from_pdf_sends_document_block(tmp_path): ...  # first content block type == "document"
```

- [ ] **Step 2:** Run `uv run pytest tests/test_extract.py -v` → FAIL.
- [ ] **Step 3:** Implement per Interfaces. Create the client with the SDK default retries (`max_retries=2` default is fine).
- [ ] **Step 4:** Run → 5 PASS.
- [ ] **Step 5:** Commit `feat: extract invoice fields with Claude structured output`.

### Task 5: Evaluation command

**Files:**
- Create: `src/invoice_pipeline/eval/__init__.py`, `eval/metrics.py`, `eval/__main__.py`, `src/invoice_pipeline/pricing.py`
- Test: `tests/test_eval.py`

**Interfaces:**
- Consumes: `FIELDS`, `flatten` (Task 1), manifest format (Task 2), `get_text`, `TesseractEngine` (Task 3), `extract_from_text`, `extract_from_pdf`, `ExtractionError`, `Extraction` (Task 4)
- Produces:
  - `pricing.PRICES: dict[str, tuple[float, float]]` — USD per 1M input/output tokens; copy values from the official pricing page at implementation time and cite the URL + date in a comment
  - `@dataclass DocResult`: `id`, `variant`, `model`, `mode: Literal["pipeline", "native"]`, `predicted: dict | None`, `truth: dict`, `cost_usd: float`, `latency_s: float`, `error: str | None`
  - `summarize(results: list[DocResult]) -> dict` — keyed by `(model, mode, variant)` plus `"all"` per (model, mode): `field_accuracy: dict[str, float]` over `FIELDS`, `doc_exact_rate`, `mean_cost_usd`, `mean_latency_s`, `error_count`. A `predicted=None` document counts every field wrong
  - `render_markdown(summary: dict) -> str`
  - CLI: `uv run python -m invoice_pipeline.eval --data data/synth --models claude-haiku-5-5 claude-sonnet-5-5 --modes pipeline native --limit 60 --out reports/` → writes `reports/{timestamp}.json` (all `DocResult`s + summary) and `reports/{timestamp}.md`, prints the markdown

- [ ] **Step 1: Write failing tests** on hand-built `DocResult`s (no API):

```python
def test_field_accuracy_and_exact_rate(): ...  # 2 docs, one wrong total → total_amount 0.5, doc_exact_rate 0.5
def test_error_doc_counts_all_fields_wrong(): ...  # predicted None → every field accuracy 0.0, error_count 1
def test_split_by_variant(): ...  # digital and scanned keys present with separate numbers
def test_cli_with_fake_extractor(tmp_path, monkeypatch): ...  # monkeypatch extract_* to return truth; synth --n 4; CLI → md contains "1.00" and json has 4 results per (model, mode)
```

- [ ] **Step 2:** Run `uv run pytest tests/test_eval.py -v` → FAIL.
- [ ] **Step 3:** Implement per Interfaces. Catch `ExtractionError` and `anthropic.APIError` per document so one bad document never stops the run.
- [ ] **Step 4:** Run full suite `uv run pytest -v` → all PASS (Tesseract test may SKIP).
- [ ] **Step 5: Live smoke run (manual, costs a little):** put the key in `.env`, run `uv run python -m invoice_pipeline.synth --n 20 --seed 42 --out data/synth`, then the eval CLI with `--models claude-haiku-5-5 --modes pipeline native --limit 20`. Expected: a markdown table with field accuracy per variant, `error_count` 0 or explained. Paste the table into the PR/commit description, not into the repo.
- [ ] **Step 6:** Commit `feat: add evaluation command with accuracy, cost and latency metrics`.

---

## Definition of done for week 1

- `uv run pytest` green with no network.
- One command produces a results table comparing pipeline vs native baseline, split by digital vs scanned.
- Week 2 starts from `Invoice`, `flatten`, `get_text`, `extract_from_text` unchanged.
- Deferred to week 2 (needs validation rules): review-routing rate and rule error-catch rate metrics.
- Eval command is `uv run python -m invoice_pipeline.eval` (the spec's "one command"; a bare `python -m eval` would shadow nothing but is ambiguous next to the builtin, so the package-qualified name is used).
