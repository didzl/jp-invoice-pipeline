# Week 4: Hardening, Model Comparison, README and Demo

**Goal:** Close the three security gaps a reviewer would spot first, publish a Haiku vs Sonnet comparison on 50 synthetic invoices, and make the README and a 2-minute demo tell the whole story.

**Spec:** `docs/superpowers/specs/2026-11-29-jp-invoice-pipeline-design.md`

## Global Constraints

- Earlier weeks' constraints still hold (English code/commits, Conventional Commits, commit per task after tests pass, never push or merge without asking, tests never call the real API, secrets only in `.env`).
- Branch: `day4`. Merge commit into main: `feat: merge day4 - ...`.
- Decisions (user-approved):
  - Upload limit: 20 MB per request, module constant `MAX_UPLOAD_BYTES`, checked on `Content-Length` in middleware (413); `POST /upload` without `Content-Length` gets 411.
  - Origin check on unsafe methods only: no `Origin` header → allowed; `Origin` whose host differs from `Host`, or `Origin: null` → 403.
  - Image runs as a non-root user; `ADD --chmod=644` for `jpn.traineddata` so Tesseract can still read it.
  - Comparison: new `data/synth50` (50 docs, fixed seed), Haiku and Sonnet, pipeline and native, identical prompt and settings, one run. Ask before the paid run with the verified price.
  - README: one summary table plus error analysis and a model recommendation; the full report is copied to `docs/results/`. Mermaid architecture diagram. Known limitations lists the remaining deferred minors.
  - Demo script: English, UI flow, compose already up; terminal only in the last 10 s.
- Out of scope: deploy, human correction-rate metric, the other deferred minors.

## Tasks

1. **Web hardening** — `web/app.py` middleware; tests in `tests/test_web.py` (413, 411, cross-origin 403, `null` 403, same-origin allowed, GET with foreign Origin allowed).
2. **Non-root image** — `Dockerfile`. Verify: `docker compose run --rm worker sh -c "whoami && tesseract --list-langs"` prints `app` and `jpn`; one scanned PDF reaches `registered` through compose.
3. **Comparison run** — re-check `pricing.py`; generate `data/synth50`; `--limit 2` smoke run; full run in the background; copy report to `docs/results/`.
4. **README** — status, Mermaid diagram, results, recommendation, Known limitations.
5. **Demo script** — `docs/demo-script.md`, about 280 words.
