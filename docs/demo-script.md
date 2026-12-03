# Demo script (2 minutes)

Setup before recording:

1. `data/synth/suppliers.json` exists (run the `synth` command from the README); the mock ERP reads its supplier master from there.
2. `docker compose down -v`, then `docker compose up --build`, so the database starts empty.
3. The browser is on `http://localhost:8000`.

Have ready:

- `inv-0000.pdf`–`inv-0004.pdf` from `data/synth` (in the supplier master, so they register; 0001 and 0003 are scanned)
- `inv-0011.pdf` from `data/synth` (scanned; Tesseract reads the issuer 太田印刷 as 太田印届, so it lands in `needs_review`)
- `docs/results/` open in a second tab

| Time | Screen | Narration |
|---|---|---|
| 0:00–0:15 | Empty document list | "Japanese companies still receive thousands of invoices as PDFs, many of them scanned. This pipeline reads them with Claude, checks them with deterministic rules, and registers them in an ERP, with a person in the loop only when a rule fails." |
| 0:15–0:35 | Drag five PDFs into the upload form; counts change from `uploaded` to `registered` | "I upload five invoices, two of them scanned. A worker claims each one from a Postgres queue, reads the text layer or runs Japanese OCR, and asks Claude for structured fields: issuer, registration number, dates, totals and tax per rate." |
| 0:35–0:55 | Open a registered document: PDF on the left, fields on the right | "The extraction is saved before the ERP is called, so an ERP outage never pays for extraction twice. Registration uses an idempotency key from the PDF hash, so a crash and retry cannot create a duplicate invoice." |
| 0:55–1:25 | Upload `inv-0011.pdf`; open it in `needs_review`; show the `supplier_match` failure; change 印届 to 印刷, approve; it shows `Registered as ERP-...` | "This scan came out slightly wrong: OCR read one kanji of the issuer's name as a similar-looking one, so the name no longer matches the supplier master for that registration number. The reviewer sees exactly which rule failed, fixes one character and approves. The correction goes through the same rules as the model's output, and the model's original answer is kept, so we can measure how often people had to step in." |
| 1:25–1:50 | Results table in `docs/results/` | "Which model? I ran Haiku and Sonnet on 50 synthetic invoices, digital and scanned, through both the OCR pipeline and native PDF input. Haiku reading the PDF directly got all 50 right for less than a twentieth of a cent each. Through OCR text it missed 3 of 25 scans; the rules flagged the two misread registration numbers, but a one-yen tax split passes every rule. Sonnet fixed the OCR noise, but at 15 times the price. So Haiku with native PDF input is the default I recommend." |
| 1:50–2:00 | Terminal: `docker compose ps` | "Everything runs from one `docker compose up`: Postgres, the worker, the review UI and a mock ERP. CI runs the tests on every push. Thanks for watching." |
