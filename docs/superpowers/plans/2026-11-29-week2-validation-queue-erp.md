# Week 2: Validation, Queue Worker and Mock ERP Implementation Plan

> **For agentic workers:** REQUIRED SUB-SKILL: Use superpowers:subagent-driven-development (recommended) or superpowers:executing-plans to implement this plan task-by-task. Steps use checkbox (`- [ ]`) syntax for tracking.

**Goal:** Uploaded invoice PDFs flow through a PostgreSQL-backed queue: a worker extracts them, deterministic rules decide `registered` or `needs_review`, and clean invoices are registered into a mock ERP exactly once.

**Architecture:** `validate` holds the four spec rules as pure functions. `store` owns the PostgreSQL schema and SQL (psycopg 3, no ORM). The worker runs two queue stages, each claimed with `SELECT ... FOR UPDATE SKIP LOCKED`: stage A `uploaded → extracted` (paid LLM call, result persisted as JSONB), stage B `extracted → registered | needs_review` (rules + ERP). Splitting the stages means an ERP outage retries only stage B and never pays for extraction twice. `mock_erp` is a separate FastAPI app that owns the supplier master and honors an `Idempotency-Key` header.

**Tech Stack:** Python 3.12, uv, psycopg 3 (`psycopg[binary]`), PostgreSQL 17 in Docker Compose, FastAPI, uvicorn, httpx, pytest. Week-1 modules unchanged except `synth`.

**Spec:** `docs/superpowers/specs/2026-11-29-jp-invoice-pipeline-design.md`

## Global Constraints

- Everything in the week-1 plan's Global Constraints still holds (English code/commits, Conventional Commits, commit per task after tests pass, **never push without asking**, `Co-Authored-By: Claude Opus 5.5 <noreply@anthropic.com>`, tests never call the real API, secrets only in `.env`).
- Decisions for this week (user-approved): Postgres via `docker-compose.yml` with a single `db` service (app services join in week 3); psycopg 3 with raw SQL; supplier master = `suppliers.json` written by `synth`, matched by registration number then exact normalized name; extraction mode = `pipeline` only (no routing to native).
- States, exactly: `uploaded`, `extracted`, `needs_review`, `registered`, `failed`.
- Rule ids, exactly: `registration_format`, `tax_sum`, `due_date_order`, `supplier_match`.
- `DATABASE_URL` default `postgresql://invoice:invoice@localhost:5432/invoice`; `ERP_URL` default `http://localhost:8001`. Both go in `.env.example` with these values (they are not secrets).
- DB tests skip (not fail) when Postgres is unreachable; the executor must still run them with Postgres up before each commit that touches `store` or `worker`.
- `MAX_ATTEMPTS = 3`, `RETRY_DELAYS_S = (10, 60)` (delay after attempt 1 and 2; attempt 3 failing → `failed`).

## Review Focus

1. Two workers polling at once must never process the same document. Pinned in Task 5 (`test_skip_locked_second_worker_gets_other_doc`).
2. ERP registered the invoice but the DB commit failed → the retry must not create a second ERP invoice. Pinned in Task 3 (`test_same_key_replays_same_invoice`) and Task 5 (`test_stage_b_retry_uses_same_idempotency_key`).
3. A document whose extraction always raises must end in `failed` after 3 attempts, not loop forever, and must wait `next_attempt_at` between tries. Pinned in Task 5 (`test_poison_doc_fails_after_max_attempts`).
4. Uploading the same PDF twice → one row. Pinned in Task 4 (`test_insert_same_pdf_twice_returns_same_id`).
5. Missing optional fields (no registration number, no due date, no tax lines) and OCR name noise (full-width, spaces) → rules return failures or pass, never raise. Pinned in Task 1.

---

### Task 1: Validation rules

**Files:**
- Create: `src/invoice_pipeline/validate.py`
- Test: `tests/test_validate.py`

**Interfaces:**
- Consumes: `Invoice`, `TaxLine` (schema), `normalize_text` (normalize)
- Produces:
  - `@dataclass(frozen=True) class RuleFailure: rule: str; detail: str`
  - `validate(inv: Invoice, find_supplier: Callable[[str], str | None]) -> list[RuleFailure]` — `find_supplier(registration_number)` returns the master's issuer name or `None`. Empty list = clean. Failures in rule-id order above.

- [ ] **Step 1: Write failing tests** (`_inv(**overrides)` helper builds a clean invoice: reg `T1234567890123`, issue 2024-04-01, due 2024-04-30, one 10% line 1000/100, total 1100, issuer `株式会社ABC`; `MASTER = {"T1234567890123": "株式会社ABC"}.get`):

```python
def test_clean_invoice_passes():
    assert validate(_inv(), MASTER) == []

def test_registration_format():
    for bad in [None, "T123", "1234567890123", "T12345678901234", "TABCDEFGHIJKLM"]:
        assert "registration_format" in _rules(validate(_inv(registration_number=bad), MASTER))

def test_tax_sum_mismatch():
    assert _rules(validate(_inv(total_amount=1101), MASTER)) == ["tax_sum"]

def test_no_tax_lines_fails_tax_sum_without_raising():
    assert "tax_sum" in _rules(validate(_inv(tax_lines=[]), MASTER))

def test_due_before_issue_fails_and_missing_due_passes():
    assert _rules(validate(_inv(due_date=date(2024, 3, 31)), MASTER)) == ["due_date_order"]
    assert validate(_inv(due_date=None), MASTER) == []

def test_supplier_unknown_or_name_mismatch():
    assert _rules(validate(_inv(issuer_name="株式会社XYZ"), MASTER)) == ["supplier_match"]
    unknown = {"T1234567890123": None}.get
    assert _rules(validate(_inv(), unknown)) == ["supplier_match"]

def test_supplier_name_compared_after_normalization():
    assert validate(_inv(issuer_name="株式会社　ＡＢＣ"), MASTER) == []

def test_missing_registration_skips_lookup():
    calls = []
    validate(_inv(registration_number=None), lambda r: calls.append(r))
    assert calls == []   # supplier_match fails with detail "no registration number"
```

- [ ] **Step 2:** Run `uv run pytest tests/test_validate.py -q` → FAIL (`ModuleNotFoundError: invoice_pipeline.validate`).
- [ ] **Step 3:** Implement. Registration regex `^T\d{13}$` on `normalize_text(value)`. Name compare: `normalize_text(master) == normalize_text(inv.issuer_name)`.
- [ ] **Step 4:** Run the same command → PASS; run `uv run pytest -q` → all green.
- [ ] **Step 5:** Commit `feat: add deterministic validation rules` (include this plan file in the commit).

### Task 2: Supplier master in synthetic data

**Files:**
- Modify: `src/invoice_pipeline/synth/__main__.py`
- Test: `tests/test_synth.py`

**Interfaces:**
- Produces: `{out}/suppliers.json` — JSON list of `{"registration_number": str, "name": str}`, one per generated invoice that has a registration number, **except** invoices with `i % 10 == 9` (so the `supplier_match` rule has real misses). No change to the RNG sequence, so existing invoices stay identical for a given seed.

- [ ] **Step 1: Write failing test** `test_cli_writes_supplier_master_with_deliberate_gaps`: run `main(["--n", "20", "--seed", "1", "--out", tmp])`; load `suppliers.json`; assert every entry's `registration_number` matches `^T\d{13}$`; assert issuers of `inv-0009` and `inv-0019` are absent; assert every other invoice with a registration number is present with its exact `issuer_name`.
- [ ] **Step 2:** Run `uv run pytest tests/test_synth.py -q` → FAIL (`suppliers.json` missing).
- [ ] **Step 3:** Implement in `main`.
- [ ] **Step 4:** Run → PASS; `uv run pytest -q` → all green.
- [ ] **Step 5:** Commit `feat: write supplier master alongside synthetic invoices`.

### Task 3: Mock ERP service and client

**Files:**
- Create: `src/mock_erp/__init__.py`, `src/mock_erp/app.py`, `src/invoice_pipeline/erp_client.py`
- Modify: `pyproject.toml` (add `fastapi`, `uvicorn`, `httpx`; register `mock_erp` as a second package for uv_build — if uv_build cannot build two top-level packages, move it to `src/invoice_pipeline/mock_erp/` and ledger the ruling)
- Test: `tests/test_mock_erp.py`

**Interfaces:**
- Produces:
  - `create_app(suppliers: list[dict]) -> FastAPI`; module-level `app` loads `SUPPLIERS_PATH` env (default `data/synth/suppliers.json`). State is in memory (`shortcut: registrations are lost on restart, fine for a mock`).
  - `GET /suppliers/{registration_number}` → 200 `{"registration_number", "name"}` | 404.
  - `POST /invoices`, body = `Invoice` JSON, header `Idempotency-Key` required (missing → 400). First call → 201 `{"invoice_id": "ERP-000001"}` (zero-padded counter). Same key + same body → 200 with the same `invoice_id`. Same key + different body → 409. Registration number not in master → 422.
  - `class ErpError(Exception)`; `class ErpClient: __init__(self, http: httpx.Client)`; `find_supplier(self, registration_number: str) -> str | None`; `register(self, inv: Invoice, idempotency_key: str) -> str` (returns `invoice_id`; any non-2xx → `ErpError`). `http` carries the base URL, so tests pass FastAPI's `TestClient`.

- [ ] **Step 1: Write failing tests** using `ErpClient(TestClient(create_app([{"registration_number": "T1234567890123", "name": "株式会社ABC"}])))`:
  - `test_find_supplier_hit_and_miss`: hit → `"株式会社ABC"`, `T0000000000000` → `None`.
  - `test_same_key_replays_same_invoice`: `register(inv, "k1")` twice → same id; `GET`-free check that a second key gives `ERP-000002`.
  - `test_same_key_different_body_conflicts`: second call with changed `total_amount` → `ErpError` and raw status 409.
  - `test_missing_key_is_400` and `test_unknown_supplier_is_422` (raw `TestClient` calls).
- [ ] **Step 2:** Run `uv run pytest tests/test_mock_erp.py -q` → FAIL (import error).
- [ ] **Step 3:** `uv add fastapi uvicorn httpx`, implement app and client. Compare bodies as `Invoice.model_dump(mode="json")` dicts.
- [ ] **Step 4:** Run → PASS; full suite green. Manual check: `uv run uvicorn mock_erp.app:app --port 8001` starts and `GET /docs` returns 200.
- [ ] **Step 5:** Commit `feat: add mock ERP with idempotent invoice registration`.

### Task 4: PostgreSQL store and ingest

**Files:**
- Create: `docker-compose.yml`, `src/invoice_pipeline/store/__init__.py`, `src/invoice_pipeline/store/schema.sql`, `src/invoice_pipeline/ingest.py`, `tests/conftest.py`
- Modify: `pyproject.toml` (`psycopg[binary]`), `.env.example`
- Test: `tests/test_store.py`

**Interfaces:**
- Produces:
  - `docker-compose.yml`: service `db`, image `postgres:17`, env `POSTGRES_USER/PASSWORD/DB=invoice`, port `5432:5432`, named volume `pgdata`, `pg_isready` healthcheck.
  - `schema.sql` (idempotent, `IF NOT EXISTS`): table `documents(id bigserial pk, filename text not null, sha256 text not null unique, pdf bytea not null, status text not null default 'uploaded' check (status in the five states), attempts int not null default 0, next_attempt_at timestamptz not null default now(), last_error text, extraction jsonb, failures jsonb, erp_invoice_id text, created_at/updated_at timestamptz not null default now())`; partial index on `(next_attempt_at)` where status in `('uploaded','extracted')`.
  - `connect(url: str | None = None) -> psycopg.Connection` (`row_factory=dict_row`, url falls back to `DATABASE_URL` env then the default); `migrate(conn) -> None`; `insert_document(conn, filename: str, pdf: bytes) -> int` (`ON CONFLICT (sha256) DO NOTHING`, returns existing id on conflict); `status_counts(conn) -> dict[str, int]`.
  - `python -m invoice_pipeline.ingest PATH...` (a directory expands to its `*.pdf`, since PowerShell does not expand globs) → migrates, inserts each PDF, prints `id filename`.
  - `tests/conftest.py`: fixture `db_url` creates schema `t_<uuid hex>`, runs `migrate` inside it, yields a URL whose `options=-csearch_path=t_<hex>`, drops the schema after; `pytest.skip("Postgres not reachable")` if the connection fails.

- [ ] **Step 1:** Write `docker-compose.yml`; start Docker Desktop; run `docker compose up -d db` → `docker compose ps` shows `db` healthy.
- [ ] **Step 2: Write failing tests:** `test_insert_same_pdf_twice_returns_same_id` (same bytes, two filenames → same id, `status_counts == {"uploaded": 1}`); `test_migrate_is_idempotent` (call twice, no error); `test_status_check_rejects_unknown_state` (`UPDATE ... SET status='done'` → `psycopg.errors.CheckViolation`).
- [ ] **Step 3:** Run `uv run pytest tests/test_store.py -q` → FAIL (import error), not SKIP.
- [ ] **Step 4:** `uv add "psycopg[binary]"`, implement. Load `schema.sql` with `importlib.resources`.
- [ ] **Step 5:** Run → PASS; full suite green. `docker compose stop db` then re-run → tests SKIP, not error.
- [ ] **Step 6:** Commit `feat: add PostgreSQL document store and ingest command`.

### Task 5: Queue worker with retries

**Files:**
- Create: `src/invoice_pipeline/worker.py`
- Test: `tests/test_worker.py`

**Interfaces:**
- Consumes: `store.connect`, `validate`, `ErpClient`/`ErpError`, `Extraction`, `get_text`, `extract_from_text`, `cost_usd`
- Produces:
  - `@dataclass class WorkerDeps: extract: Callable[[Path], Extraction]; erp: ErpClient` (anything with `find_supplier`/`register`).
  - `process_one(conn, deps: WorkerDeps) -> int | None` — claims the oldest due document (`status in ('uploaded','extracted') and next_attempt_at <= now() order by id limit 1 for update skip locked`), runs one stage, commits, returns its id; `None` when nothing is due.
  - Stage A (`uploaded`): write PDF bytes to a temp file, `deps.extract(path)`; store `extraction = {"invoice": ..., "model", "input_tokens", "output_tokens", "cost_usd"}`; status `extracted`; reset `attempts` to 0.
  - Stage B (`extracted`): `validate(Invoice(**extraction["invoice"]), deps.erp.find_supplier)`; failures → store as list of `{"rule","detail"}`, status `needs_review`; none → `deps.erp.register(inv, f"invoice-{sha256}")`, store `erp_invoice_id`, status `registered`.
  - On any exception in a stage: the stage's work runs in a savepoint (`conn.transaction()` nested), which rolls back; then in the outer transaction `attempts += 1`, `last_error = "<Type>: <msg>"`, and either `next_attempt_at = now() + RETRY_DELAYS_S[attempts-1]` or, at `MAX_ATTEMPTS`, status `failed`. The row lock is held for the whole stage, so a hard crash rolls back and the doc is simply reclaimed (`shortcut: a crash does not count as an attempt; add a processing state with a lease if crashes become common`).
  - `main()` for `python -m invoice_pipeline.worker [--once] [--poll 2.0] [--model claude-haiku-5-5]`: loads `.env` (reuse `eval.__main__._load_dotenv`, moving it to a shared `invoice_pipeline/env.py` if importing from `eval` feels wrong), builds real deps (`get_text` + `extract_from_text` with `TesseractEngine`, `ErpClient(httpx.Client(base_url=ERP_URL))`), loops `process_one` and sleeps `--poll` when idle; `--once` drains the queue then exits.

- [ ] **Step 1: Write failing tests** (all use `db_url`; fake `extract` returns an `Extraction` built from a fixed clean invoice; fake ERP records calls):
  - `test_happy_path_registers`: two `process_one` calls → `registered`, `erp_invoice_id` set, `extraction["cost_usd"] > 0`.
  - `test_rule_failure_goes_to_review_and_skips_erp`: fake supplier lookup returns `None` → `needs_review`, `failures[0]["rule"] == "supplier_match"`, `register` never called.
  - `test_poison_doc_fails_after_max_attempts`: `extract` raises `ExtractionError`; after call 1 status `uploaded`, `attempts == 1`, `next_attempt_at > now()`, and an immediate second `process_one` returns `None`; force `next_attempt_at = now()` between calls; after the 3rd failure status `failed`, `last_error` starts with `ExtractionError`.
  - `test_stage_b_retry_uses_same_idempotency_key`: `register` raises `ErpError` once then succeeds → status `registered`, both calls got `invoice-<sha256>`, `extract` called exactly once.
  - `test_skip_locked_second_worker_gets_other_doc`: insert two docs; open conn1, run the claim query in an open transaction; `process_one(conn2, deps)` returns the other id; conn1's doc is untouched.
- [ ] **Step 2:** With Postgres up, `uv run pytest tests/test_worker.py -q` → FAIL (import error).
- [ ] **Step 3:** Implement. Expose the claim SQL as `claim(conn) -> dict | None` so the SKIP LOCKED test can reuse it.
- [ ] **Step 4:** Run → PASS; full suite green with Postgres up.
- [ ] **Step 5:** Commit `feat: add queue worker with two-stage processing and retries`.

### Task 6: End-to-end run and README

**Files:**
- Modify: `README.md` (status line; "How it works" diagram gains the queue, states and ERP; a "Run the pipeline" section with the commands below)

- [ ] **Step 1:** **Ask the user before this step** (it calls the paid API, about $0.01). Then: `docker compose up -d db`; `uv run python -m invoice_pipeline.synth --n 10 --seed 7 --out data/e2e`; start ERP with `SUPPLIERS_PATH=data/e2e/suppliers.json`; `uv run python -m invoice_pipeline.ingest data/e2e`; `uv run python -m invoice_pipeline.worker --once`.
  Expected: no document left in `uploaded`/`extracted`; `inv-0009` is `needs_review` with `supplier_match` among its failures; every `registered` row has an `erp_invoice_id`; re-running ingest + worker creates no new ERP invoices.
- [ ] **Step 2:** Put the resulting status counts in the README.
- [ ] **Step 3:** Commit `docs: describe the queue pipeline and week-2 run`. Do not push.

---

Not in this plan: the spec's review-routing rate and rule error-catch rate metrics join the eval in week 4, once there is a review queue to measure; the HTMX review screen and app containers in Compose are week 3.
