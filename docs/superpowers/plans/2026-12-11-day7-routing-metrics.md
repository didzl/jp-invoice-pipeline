# Day 7: review-routing and rule catch-rate metrics

**Goal:** close the last spec gap in evaluation. The spec asks for the review-routing rate and the rule error-catch rate; both were deferred in weeks 2–4 and never built.

**Definitions** (over documents extracted without an error):

- **routed**: share whose predicted invoice fails at least one rule, so it would go to `needs_review`.
- **catch**: of documents with any wrong field (predicted != truth), the share that is routed. `-` when nothing is wrong.
- **escaped**: count of wrong documents that pass every rule, so they would reach the ERP unreviewed.

Ground truth can fail rules too (no registration number; every 10th supplier is left out of the master), so routed is never 0.

**Approach:**

- Rebuild an `Invoice` from the flattened prediction. `flatten` keeps everything `validate` reads.
- Look suppliers up in `<data>/suppliers.json`, the same file the mock ERP serves.
- `summarize(results, find_supplier)` runs `validate`. `DocResult` is unchanged, so old reports still load.
- `--rescore <report.json>` recomputes the summary from saved results without calling the API.

## Task 1: metrics and `--rescore`

**Files:** `src/invoice_pipeline/eval/metrics.py`, `src/invoice_pipeline/eval/__main__.py`, `tests/test_eval.py`

1. Write failing tests:
   - routed, catch and escaped on hand-built results;
   - catch is `None` with no wrong documents;
   - `--rescore` reads a report and adds no API calls.
2. Implement `unflatten`, the supplier lookup, the new `_stats` keys and the markdown columns, then `--rescore`.
3. Run `uv run pytest`, then commit `feat: add review-routing and rule catch-rate metrics to eval`.

## Task 2: rescore compare50 and update the README

1. Run `uv run python -m invoice_pipeline.eval --rescore reports/compare50/20261203-152115.json --data data/synth50 --out reports/rescore`.
2. Add the routed, catch and escaped numbers to the README comparison section. Replace the "rules catch" prose with the measured result.
3. Commit `docs: report review-routing and catch rates`.

**Verification:** `uv run pytest` passes. The Haiku pipeline group shows catch 1.00 and escaped 0.

**Out of scope:** the human correction-rate metric, and a paid rerun.
