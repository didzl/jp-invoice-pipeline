# jp-invoice-pipeline — Design

Status: confirmed 2026-11-29. Portfolio project targeting FDE roles. MVP budget: 2–4 weeks, 5–10 h/week.

## Problem

Japanese companies receive invoices (請求書) as PDFs, digital or scanned. Staff re-key header data and tax breakdowns into ERP. This project extracts those fields with an LLM, validates them with deterministic rules, routes failures to a human review screen, and registers clean invoices into an ERP API.

## Decisions

| Area | Decision |
|---|---|
| Language / LLM | Python 3.12, FastAPI, Pydantic v2, Claude API (compare `claude-sonnet-5-5` vs `claude-haiku-5-5`) |
| Extraction path | `pdfplumber` text layer first; if no usable text, Tesseract OCR (`jpn`); then Claude structured output against a Pydantic schema. OCR engine behind an interface |
| Fields | issuer name, registration number (`T` + 13 digits), issue date, due date, total amount (tax incl.), per-rate (8% / 10%) taxable amount and tax amount |
| Review routing | Deterministic rules only: registration number format, sum of per-rate amounts equals total, due date not before issue date, issuer matches supplier master. Any failure → review queue |
| Processing | PostgreSQL as queue (`SELECT ... FOR UPDATE SKIP LOCKED`), separate worker container, retries. States: `uploaded → extracted → needs_review / registered`, `failed` |
| Target system | Mock ERP FastAPI service in the same Compose; idempotency key, supplier lookup |
| UI | FastAPI + Jinja + HTMX review screen |
| Storage | PostgreSQL; extraction result in a JSONB column |
| Data | Synthetic invoices from templates with auto ground truth; 3–5 layouts; digital and scanned variants |
| Evaluation | After normalization: per-field accuracy, document exact-match rate, review-routing rate and rule error-catch rate, cost and latency per document per model, split by digital vs scanned. Baseline: Claude native PDF input. One command runs it |
| Infra | Docker Compose; optional PaaS deploy. Kubernetes is post-MVP |
| Quality | pytest + GitHub Actions; CI uses recorded LLM responses, never the real API. Secrets only in `.env`; commit `.env.example` |
| License | MIT |

## Milestones

1. Week 1: synthetic data generator, extraction path, schema, evaluation script
2. Week 2: validation rules, Postgres queue worker, state transitions, mock ERP with idempotent registration
3. Week 3: HTMX review screen, Docker Compose, pytest, GitHub Actions
4. Week 4: model comparison run, English README (architecture diagram, results table), 2-minute demo video, optional deploy

## Out of scope for MVP

Line-item extraction, self-consistency double extraction, PaddleOCR / cloud OCR, real Salesforce / SAP adapters, Kubernetes deploy.
