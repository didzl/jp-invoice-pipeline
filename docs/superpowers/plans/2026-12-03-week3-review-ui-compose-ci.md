# Week 3: Review UI, Docker Compose and CI Implementation Plan

> **For agentic workers:** REQUIRED SUB-SKILL: Use superpowers:subagent-driven-development (recommended) or superpowers:executing-plans to implement this plan task-by-task. Steps use checkbox (`- [ ]`) syntax for tracking.

**Goal:** A person can upload invoices in a browser, watch them flow through the queue, and fix, approve or reject the ones that need review; the whole system starts with one `docker compose up`, and CI proves it on every push.

**Architecture:** A new `review` module holds the human actions (approve with edits, reject) and shares the "validate, then register" step with the worker, so a corrected invoice passes exactly the same rules as an extracted one. A FastAPI + Jinja + HTMX app (`invoice_pipeline.web`) serves the upload form, the document list and the review screen. One Dockerfile builds one image that runs as `erp`, `worker` and `web`; Compose adds `db`. GitHub Actions runs pytest against a Postgres service and checks that the image builds.

**Tech Stack:** FastAPI, Jinja2, python-multipart, HTMX 2.0.4 (from cdn.jsdelivr.net), Docker Compose, GitHub Actions (`astral-sh/setup-uv`). Everything from weeks 1–2.

**Spec:** `docs/superpowers/specs/2026-11-29-jp-invoice-pipeline-design.md`

## Global Constraints

- Week-1 and week-2 Global Constraints still hold (English code/commits, Conventional Commits, commit per task after tests pass, **never push without asking**, `Co-Authored-By: Claude Opus 5.5 <noreply@anthropic.com>`, tests never call the real API, secrets only in `.env`).
- Decisions for this week (user-approved): reviewers can edit fields, approve (rules re-run, register only if they pass) and reject; new state `rejected`; upload form and status-filtered list in the UI; no authentication (README says local demo only); one Dockerfile for `erp`/`worker`/`web` plus `db` in Compose, worker `restart: unless-stopped`; CI runs pytest and `docker compose build`; fix the three deferred week-2 minors that live in files touched this week.
- States, exactly: `uploaded`, `extracted`, `needs_review`, `registered`, `failed`, `rejected`.
- The original model output in `extraction` is never overwritten; a reviewer's version goes to a new `corrected jsonb` column (so week 4 can measure how often humans had to fix the model).
- Idempotency key for an approval is the same `invoice-<sha256>` the worker uses.
- Merge commit into main at the end: `feat: merge day3 - ...` (user's naming).
- Tesseract `jpn` model everywhere is `tessdata_best` (the one used locally), downloaded from `https://raw.githubusercontent.com/tesseract-ocr/tessdata_best/main/jpn.traineddata`.

## Review Focus

1. Approving with edits that still break a rule must not register anything and must show the failures again, with the reviewer's edits kept in the form. Pinned in Task 1 (`test_approve_with_remaining_failure_stays_in_review`) and Task 2 (`test_approve_form_shows_failures_and_keeps_input`).
2. Approving a document that is not `needs_review` (already registered, double click, two reviewers) must not register twice. Pinned in Task 1 (`test_approve_only_from_needs_review`).
3. The ERP is down when the reviewer clicks approve → the document stays `needs_review`, nothing is half-written, the page shows the error. Pinned in Task 1 (`test_approve_erp_error_leaves_doc_untouched`).
4. Non-numeric or empty amount/date in the form → a readable error, not a 500. Pinned in Task 2 (`test_approve_form_rejects_bad_number`).
5. `web` and `worker` start at the same time and both run `migrate` → no error from the concurrent `ALTER TABLE`. Pinned in Task 1 (`test_migrate_concurrently`).

---

### Task 1: Review actions and schema changes

**Files:**
- Modify: `src/invoice_pipeline/store/schema.sql`, `src/invoice_pipeline/store/__init__.py`, `src/invoice_pipeline/worker.py`
- Create: `src/invoice_pipeline/review.py`
- Test: `tests/test_review.py`, `tests/test_store.py`

**Interfaces:**
- Consumes: `validate`, `RuleFailure`, `ErpClient`/`ErpError`, `normalize_text`, `Invoice`, store helpers, `tests/test_worker.py`'s `CLEAN` and `FakeErp` (move both to `tests/conftest.py` or a `tests/fakes.py` so both test files share them).
- Produces:
  - `schema.sql` additions, idempotent: status check recreated with `rejected` (`ALTER TABLE documents DROP CONSTRAINT IF EXISTS documents_status_check; ALTER TABLE documents ADD CONSTRAINT documents_status_check CHECK (...six states...)`); `ADD COLUMN IF NOT EXISTS corrected jsonb`, `ADD COLUMN IF NOT EXISTS review_note text`.
  - `migrate(conn)` takes `pg_advisory_xact_lock(7_324_001)` before running the script (concurrent starters serialize).
  - `settle(conn, doc_id: int, sha256: str, inv: Invoice, erp) -> list[RuleFailure]` in `worker.py` — the current `_stage_b` body (normalize registration number, validate, `needs_review` + failures, or register + `registered`) extracted as a public function; `_stage_b` becomes a call to it. Clears `failures` to NULL when registering.
  - `review.approve(conn, doc_id: int, inv: Invoice, erp) -> list[RuleFailure]` — in one transaction: `SELECT ... FOR UPDATE` the row; if status is not `needs_review` raise `review.NotReviewable`; store `corrected = inv` JSON; call `settle`. Returns `[]` when registered. An `ErpError` propagates and the transaction rolls back (row unchanged).
  - `review.reject(conn, doc_id: int, note: str) -> None` — only from `needs_review` (else `NotReviewable`); sets `rejected`, `review_note`.
  - `review.current_invoice(row: dict) -> Invoice` — `corrected` if present else `extraction["invoice"]`.

- [ ] **Step 1: Write failing tests** in `tests/test_review.py` (each inserts a doc, runs the worker's two stages with a `FakeErp(master={})` so it lands in `needs_review` on `supplier_match`):
  - `test_approve_with_fix_registers`: approve with `CLEAN` and `FakeErp()` → returns `[]`, status `registered`, `corrected["issuer_name"] == "株式会社ABC"`, `extraction` unchanged, `failures` is NULL.
  - `test_approve_with_remaining_failure_stays_in_review`: approve with `total_amount=9999` → returns `["tax_sum"]` (rule ids), status `needs_review`, `corrected["total_amount"] == 9999`, ERP `keys == []`.
  - `test_approve_only_from_needs_review`: approve once (registered), approve again → `NotReviewable`; ERP got exactly one call.
  - `test_approve_erp_error_leaves_doc_untouched`: ERP `register_failures=1` → `ErpError` raised; status `needs_review`, `corrected` still NULL.
  - `test_reject_sets_state_and_note`: `reject(conn, id, "duplicate of #3")` → `rejected`, note stored; second reject → `NotReviewable`.
  - In `tests/test_store.py`: `test_migrate_concurrently`: two connections each `migrate` from two threads started together → both finish without exception; `test_status_check_accepts_rejected`.
- [ ] **Step 2:** `uv run pytest tests/test_review.py tests/test_store.py -q` → FAIL (import error / check violation).
- [ ] **Step 3:** Implement. Keep `tests/test_worker.py` green after moving `CLEAN`/`FakeErp`.
- [ ] **Step 4:** Run → PASS; `uv run pytest -q` all green.
- [ ] **Step 5:** Commit `feat: add review actions and rejected state` (include this plan file).

### Task 2: Web UI (upload, list, review)

**Files:**
- Create: `src/invoice_pipeline/web/__init__.py`, `src/invoice_pipeline/web/app.py`, `src/invoice_pipeline/web/templates/{base.html,index.html,document.html,_review_panel.html}`
- Modify: `pyproject.toml` (`jinja2`, `python-multipart`)
- Test: `tests/test_web.py`

**Interfaces:**
- Consumes: Task 1's `review.approve/reject/current_invoice/NotReviewable`, `store.insert_document/status_counts/connect/migrate`, `ErpClient`, `ErpError`, `FIELDS`.
- Produces:
  - `create_app(connect: Callable[[], psycopg.Connection], erp) -> FastAPI`; module-level `app` uses `store.connect` and `ErpClient(httpx.Client(base_url=ERP_URL))`, and runs `migrate` in a startup hook.
  - `GET /` — status counts, upload form (multiple PDFs), document table (id, filename, status, ERP id, updated) newest first, `?status=` filter. HTMX polls the table every 3 s (`hx-get="/?status=..." hx-trigger="every 3s" hx-select` on the table) so the demo shows documents moving.
  - `POST /upload` — `multipart/form-data` field `files`; non-PDF (no `%PDF-` header) → 400 with message; then 303 to `/`.
  - `GET /documents/{id}` — left: `<iframe src="/documents/{id}/pdf">`; right: `_review_panel.html` with failures (rule + detail), and when `needs_review` a form with the nine `FIELDS` prefilled from `current_invoice`, Approve and Reject (with note) buttons. 404 for unknown id.
  - `GET /documents/{id}/pdf` — `application/pdf` bytes.
  - `POST /documents/{id}/approve` (form) and `POST /documents/{id}/reject` (form `note`) — return the `_review_panel.html` fragment (HTMX swaps it with `hx-target="#review"`): success message with ERP id, or the failures with the submitted values kept. Form → `Invoice`: empty optional fields → None; tax lines from the four `tax8_*`/`tax10_*` fields, a rate included when either of its fields is filled. Pydantic or int/date parse error → fragment with "Invalid input: <field>" and status 422. `ErpError` → fragment "ERP unavailable, try again" and status 502. `NotReviewable` → fragment "Already <status>" and status 409.
  - No auth: the base template footer and README say "local demo, no authentication".

- [ ] **Step 1: Write failing tests** with `TestClient(create_app(lambda: store.connect(db_url), FakeErp(...)))`:
  - `test_upload_and_list`: post two synthetic PDFs (generate with `synth` into `tmp_path`) → 303; `GET /` shows both filenames and `uploaded: 2`; posting a `.txt` → 400.
  - `test_status_filter`: one doc moved to `rejected` via SQL → `GET /?status=rejected` lists only it.
  - `test_document_page_has_pdf_and_prefilled_form`: doc in `needs_review` → page contains `/documents/{id}/pdf`, `value="T1234567890123"`, the failure rule id; `GET /documents/{id}/pdf` → `application/pdf`; `GET /documents/999999` → 404.
  - `test_approve_form_registers`: post the nine fields of `CLEAN` → 200, fragment contains `ERP-000001`, DB status `registered`.
  - `test_approve_form_shows_failures_and_keeps_input`: `total_amount=9999` → fragment contains `tax_sum` and `value="9999"`.
  - `test_approve_form_rejects_bad_number`: `total_amount=abc` → 422, fragment contains `Invalid input` and `total_amount`.
  - `test_reject_form`: → 200, status `rejected`; second post → 409.
- [ ] **Step 2:** `uv run pytest tests/test_web.py -q` → FAIL (import error).
- [ ] **Step 3:** `uv add jinja2 python-multipart`; implement. Templates: plain semantic HTML, a few lines of CSS in `base.html`, HTMX `<script src="https://cdn.jsdelivr.net/npm/htmx.org@2.0.4/dist/htmx.min.js">`. Forms also work without JS (plain POST returns the fragment inside the full page is not required; HTMX is assumed).
- [ ] **Step 4:** Run → PASS; full suite green. Manual: `uv run uvicorn invoice_pipeline.web.app:app --port 8000`, open `http://localhost:8000` in the built-in browser, upload one PDF, check it appears; screenshot for the ledger.
- [ ] **Step 5:** Commit `feat: add review web UI with upload, list and approve/reject`.

### Task 3: Container image and full Compose

**Files:**
- Create: `Dockerfile`, `.dockerignore`
- Modify: `docker-compose.yml`, `src/mock_erp/app.py`, `src/invoice_pipeline/erp_client.py`
- Test: `tests/test_mock_erp.py`

**Interfaces:**
- Produces:
  - `Dockerfile`: `python:3.12-slim`; `apt-get install -y --no-install-recommends tesseract-ocr`; `ADD` the tessdata_best `jpn.traineddata` into `/usr/share/tessdata-best/` and `ENV TESSDATA_PREFIX=/usr/share/tessdata-best`; `COPY --from=ghcr.io/astral-sh/uv:0.13.10 /uv /bin/uv`; copy `pyproject.toml uv.lock` then `uv sync --frozen --no-dev --no-install-project` (layer cache), then copy `src assets README.md` and `uv sync --frozen --no-dev`; `ENV PATH=/app/.venv/bin:$PATH`; no `CMD` default beyond `web`.
  - `.dockerignore`: `.env`, `.venv`, `data`, `reports`, `.superpowers`, `.git`, `**/__pycache__`, `.pytest_cache`.
  - `docker-compose.yml` services: `db` (unchanged); `erp` (`uvicorn mock_erp.app:app --host 0.0.0.0 --port 8001`, `SUPPLIERS_PATH=/data/synth/suppliers.json`, `./data:/data:ro`, port 8001); `worker` (`python -m invoice_pipeline.worker`, `env_file: .env`, `DATABASE_URL=postgresql://invoice:invoice@db:5432/invoice`, `ERP_URL=http://erp:8001`, `depends_on: db: service_healthy` and `erp`, `restart: unless-stopped`); `web` (`uvicorn invoice_pipeline.web.app:app --host 0.0.0.0 --port 8000`, same DB/ERP env, port 8000, `depends_on` db healthy). The image is built once (`build: .`, `image: jp-invoice-pipeline`) and reused.
  - Deferred minor fixes: `ErpClient.find_supplier` quotes the number with `urllib.parse.quote(reg, safe="")`; mock ERP guards the check-and-insert with a `threading.Lock`.
- [ ] **Step 1: Write failing test** `test_find_supplier_with_slash_is_a_miss_not_a_wrong_route`: `erp.find_supplier("T12/34")` → `None` (today it hits a 404 route or the wrong path; assert also that the request path seen by a `httpx.MockTransport` contains `%2F`). Run → FAIL.
- [ ] **Step 2:** Implement the quote and the lock; run `uv run pytest tests/test_mock_erp.py -q` → PASS.
- [ ] **Step 3:** Write `Dockerfile`, `.dockerignore`, compose. Run `docker compose build` → succeeds; `docker compose up -d` → all four services `running`/`healthy` within 2 minutes; `curl -s localhost:8000` contains the upload form; `curl -s localhost:8001/docs` → 200; `docker compose logs worker` shows no traceback (idle queue). **Do not upload a PDF here** (that would call the paid API through the worker); the paid end-to-end demo is week 4.
- [ ] **Step 4:** Check `.env` is not in the image: `docker run --rm jp-invoice-pipeline ls -a /app` has no `.env`.
- [ ] **Step 5:** Full suite green; commit `feat: containerize erp, worker and web with Docker Compose`.

### Task 4: CI and README

**Files:**
- Create: `.github/workflows/ci.yml`
- Modify: `README.md`

**Interfaces:**
- Produces:
  - `ci.yml`, on `push` and `pull_request`: job `test` on `ubuntu-latest` with `services.postgres` (`postgres:17`, user/password/db `invoice`, port 5432, `pg_isready` health options); steps: checkout, `sudo apt-get install -y tesseract-ocr`, download tessdata_best `jpn.traineddata` into `$RUNNER_TEMP/tessdata` and export `TESSDATA_PREFIX`, `astral-sh/setup-uv@v6` with `python-version: "3.12"`, `uv sync --frozen`, `uv run pytest -q`. Job `build`: checkout, `docker compose build`. No secrets used anywhere.
  - README: status line (weeks 1–3); a "Review screen" section (what a reviewer can do, the `rejected` state, "local demo, no authentication"); "Run everything with Docker" (`docker compose up --build`, then open `http://localhost:8000`); PowerShell variants for the non-Docker commands (`$env:SUPPLIERS_PATH="..."`); CI badge.
- [ ] **Step 1:** Write `ci.yml` and README changes; `uv run pytest -q` green locally.
- [ ] **Step 2:** Commit `ci: run tests against Postgres and build the image`.
- [ ] **Step 3:** **Ask the user before pushing.** After approval, merge into main with `feat: merge day3 - review UI, Docker Compose, CI`, push, and read the Actions run (`gh run watch` or `gh run view`). Expected: both jobs green. A red run is fixed on a follow-up commit, not by force-pushing.

---

Not in this plan: the paid end-to-end demo through the browser, review-routing and human-correction metrics, model comparison and the demo video are week 4.
