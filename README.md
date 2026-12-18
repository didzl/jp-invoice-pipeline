# jp-invoice-pipeline

[![CI](https://github.com/didzl/jp-invoice-pipeline/actions/workflows/ci.yml/badge.svg)](https://github.com/didzl/jp-invoice-pipeline/actions/workflows/ci.yml)

Extract structured data from Japanese invoice PDFs (請求書), digital or scanned, with Claude. Validate the result and register it in an ERP.

> Status: MVP complete (extraction, evaluation, validation rules, queue worker, mock ERP, review UI, Docker Compose, Kubernetes manifests, CI, Haiku vs Sonnet comparison). **[Watch the 2-minute demo (MP4)](docs/invoice-pipeline-demo.mp4)** · [English subtitles](docs/invoice-pipeline-demo.en.srt). The video is a synthetic fixture replay of the repository validation rules and mock ERP, not a live Claude call or a recording of the PostgreSQL-backed UI. It demonstrates normal registration, supplier mismatch and correction, safe retries, and the historical synthetic model benchmark. See the [design spec](docs/superpowers/specs/2026-11-29-jp-invoice-pipeline-design.md).

## How it works

```mermaid
flowchart LR
    user(["Reviewer"]) -->|"upload PDFs / approve / reject"| web["web<br/>FastAPI + HTMX"]
    web --> db[("PostgreSQL<br/>documents table = queue")]
    worker["worker<br/>(N replicas)"] -->|"claim: FOR UPDATE SKIP LOCKED"| db
    worker --> text["text layer<br/>(pdfplumber)"]
    text -->|"no text on page"| ocr["Tesseract OCR<br/>(jpn)"]
    text --> claude["Claude<br/>structured output"]
    ocr --> claude
    claude --> rules["deterministic rules"]
    rules -->|"pass"| erp["mock ERP<br/>Idempotency-Key"]
    rules -->|"fail"| review["needs_review"]
    web -->|"approved edits → same rules"| rules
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
- **Rules (deterministic):** registration number is `T` + 13 digits; per-rate amounts sum to the total; due date is not before issue date; the issuer matches the ERP supplier master; each rate's tax equals taxable × rate rounded the way that supplier rounds (`floor`, `half_up` (四捨五入) or `ceil`, from the supplier master; if the master does not say, any of the three is accepted).
- **Exactly-once registration:** the worker sends `Idempotency-Key: invoice-<sha256 of the PDF>`. If the ERP accepted an invoice but the worker crashed before saving that, the retry gets the same ERP id back instead of creating a duplicate.

- **Extracted fields:** issuer, qualified-invoice registration number (`T` + 13 digits), issue date, due date, total amount, and the taxable amount and tax for each rate (8% and 10%).
- **Evaluation:** synthetic invoices come with their own ground truth, which gives per-field accuracy, document exact-match rate, cost per document and latency per document. The rules run on every prediction too, which gives the review-routing rate, the catch rate (share of wrong extractions that a rule sends to review) and the escaped count (wrong extractions that would reach the ERP). Scores are reported separately for digital and scanned PDFs, and compared against sending the PDF to Claude directly ("native").

## Review screen

`http://localhost:8000` lists every document with live status counts and takes PDF uploads. Opening a document shows the PDF next to the extracted fields and the rules that failed. A reviewer can:

- **fix fields and approve**: the corrected invoice goes through the same rules as the model's; it is registered only if they pass, otherwise the failures are shown again with the edits kept;
- **reject** with a note.

The model's original output is kept unchanged; the reviewer's version is stored next to it, so how often people had to correct the model can be measured. This is a local demo: there is no authentication.

## Model comparison (50 synthetic invoices, 25 digital and 25 scanned)

Same prompt and settings for both models; one run on 2026-12-03, about $0.64 in total. Full per-field table: [docs/results](docs/results/2026-12-03-haiku-vs-sonnet-50.md).

| Model | Mode | Doc exact (digital / scanned) | $/doc | s/doc | Routed to review | Catch | Escaped |
|---|---|---|---|---|---|---|---|
| claude-haiku-5-5 | native (PDF to Claude) | 1.00 / 1.00 | 0.00044 | 2.0 | 0.12 | - | 0 |
| claude-haiku-5-5 | pipeline (text/OCR to Claude) | 1.00 / **0.88** | 0.00030 | 3.6 | 0.16 | **3/3** | **0** |
| claude-sonnet-5-5 | native | 1.00 / 1.00 | 0.00772 | 2.0 | 0.12 | - | 0 |
| claude-sonnet-5-5 | pipeline | 1.00 / 1.00 | 0.00442 | 3.5 | 0.12 | - | 0 |

Routing is 0.12 even for perfect extraction, because 6 of the 50 ground-truth invoices fail a rule by design: four issuers are left out of the supplier master and two have no registration number. All six happen to be scanned PDFs (the generator alternates digital and scanned), so do not read the routing rate by variant. Catch is `-` where there was nothing to catch. The rule metrics were recomputed from the saved run with `--rescore`, at no API cost.

All 3 misses were Haiku reading scanned PDFs through OCR text:

- two registration numbers: the leading `T` came back as `イ`, and a stray `O` was inserted (`TO0932…`). The `registration_format` rule catches both, so they go to human review instead of the ERP;
- one tax line split off by one yen (taxable 128,027 / tax 12,803 instead of 128,028 / 12,802). The sum still equals the total, so `tax_sum` passes. The `tax_rounding` rule catches this kind of miss when the supplier's rounding method is known: 128,027 × 10% = 12,802.7, and a `floor` supplier must charge 12,802. This particular invoice has no registration number, so its supplier cannot be looked up and only the any-rounding check applies, which 12,803 passes; it still went to review for the missing registration number.

So all 3 misses were routed to review and none would have reached the ERP. Two were caught by the rule aimed at the error. The third was caught only because the same invoice failed another rule.

Sonnet repaired the same OCR noise every time, at about 15× the cost.

**Recommendation:** on this data, sending the PDF directly to Haiku is the best trade-off: no misses, $0.00044 per document, and no Tesseract to install. The worker still uses the OCR pipeline today; switching it is the next decision. Caveats: the scans are synthetic and clean, and latency is from a single run, so read it as indicative.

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

## Run on Kubernetes

The same image runs from plain manifests in [`k8s/`](k8s) (Kustomize, namespace `invoice`). CI deploys them to a [kind](https://kind.sigs.k8s.io/) cluster on every push; locally, Docker Desktop's built-in Kubernetes (kubeadm mode) works too, and then the `kind` lines are not needed.

| Compose service | Kubernetes |
|---|---|
| `db` | StatefulSet `db` (1 replica, 1 Gi PVC) + headless Service |
| `erp` | Deployment + Service, supplier master from ConfigMap `suppliers` |
| `web` | Deployment + Service, readiness on `/`, waits for the DB in an initContainer |
| `worker` | Deployment, waits for the DB in an initContainer |

Prerequisites: `.env` with `ANTHROPIC_API_KEY`, and the supplier master from `uv run python -m invoice_pipeline.synth --n 20 --seed 42 --out data/synth` (as in the Docker section).

```powershell
kind create cluster --name invoice --config k8s/kind-config.yaml   # skip on Docker Desktop Kubernetes
docker build -t jp-invoice-pipeline:latest .
kind load docker-image jp-invoice-pipeline:latest --name invoice   # skip on Docker Desktop Kubernetes
kubectl create namespace invoice
kubectl -n invoice create secret generic db --from-literal=POSTGRES_USER=invoice --from-literal=POSTGRES_PASSWORD=invoice --from-literal=POSTGRES_DB=invoice --from-literal=DATABASE_URL=postgresql://invoice:invoice@db:5432/invoice
kubectl -n invoice create secret generic anthropic --from-env-file=.env
kubectl -n invoice create configmap suppliers --from-file=suppliers.json=data/synth/suppliers.json
kubectl apply -k k8s
kubectl -n invoice wait --for=condition=Available deploy --all --timeout=600s   # the first Postgres init can take minutes
kubectl -n invoice port-forward svc/web 18000:8000                 # http://localhost:18000
```

Secrets and the supplier master are created from local files and never committed. Pods only see the keys they reference. Port 18000 leaves 8000 free for Compose; nothing is exposed beyond 127.0.0.1. After a rebuild, run `kind load` again and `kubectl -n invoice rollout restart deploy`. Remove everything with `kind delete cluster --name invoice` (or `kubectl delete namespace invoice`).

## Run it without Docker

Prerequisites: [uv](https://docs.astral.sh/uv/), and Tesseract 5 with `jpn` traineddata on `PATH` (needed for scanned PDFs only).

```powershell
uv sync
uv run pytest -q                                   # no API key needed; DB tests skip without Postgres
Copy-Item .env.example .env                        # then set ANTHROPIC_API_KEY
uv run python -m invoice_pipeline.synth --n 20 --seed 42 --out data/synth
uv run python -m invoice_pipeline.eval --data data/synth --models claude-haiku-5-5 --modes pipeline native
uv run python -m invoice_pipeline.eval --rescore reports/<stamp>.json --data data/synth   # recompute metrics from a saved run, no API calls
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

## Known limitations

This is a local demo, not a hardened service. It does refuse cross-origin POSTs and uploads over 20 MB, and the container runs as a non-root user. The known gaps:

- No authentication; ports are published on 127.0.0.1 only.
- Review screen: a 409 (already reviewed) panel can show stale values; an unknown document id inside the panel returns JSON instead of HTML; an ERP 409 is reported as "ERP unavailable"; a form error on a tax line may name `tax_lines` instead of the field.
- The PDF endpoint sends no `X-Content-Type-Options: nosniff` header.
- `migrate` re-creates one constraint on every start (harmless, but noisy).
- `worker --once` exits while retries are still waiting for their next attempt time.
- Only header fields are extracted; line items are out of scope.
- Kubernetes manifests target a local cluster: one Postgres replica, no Ingress, no NetworkPolicy.

## License

MIT. The bundled IPAex Gothic font (`assets/fonts/`) is distributed under the IPA Font License.
