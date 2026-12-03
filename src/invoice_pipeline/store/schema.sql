-- Idempotent: safe to run on every start.
CREATE TABLE IF NOT EXISTS documents (
    id              bigserial PRIMARY KEY,
    filename        text NOT NULL,
    sha256          text NOT NULL UNIQUE,
    pdf             bytea NOT NULL,
    status          text NOT NULL DEFAULT 'uploaded'
                    CHECK (status IN ('uploaded', 'extracted', 'needs_review', 'registered', 'failed')),
    attempts        int NOT NULL DEFAULT 0,
    next_attempt_at timestamptz NOT NULL DEFAULT now(),
    last_error      text,
    extraction      jsonb,
    failures        jsonb,
    erp_invoice_id  text,
    created_at      timestamptz NOT NULL DEFAULT now(),
    updated_at      timestamptz NOT NULL DEFAULT now()
);

-- The worker's claim query only ever looks at due rows in the two queue states.
CREATE INDEX IF NOT EXISTS documents_due_idx ON documents (next_attempt_at)
    WHERE status IN ('uploaded', 'extracted');

-- Week 3: human review. Re-created each run so the allowed states stay in step with this file.
ALTER TABLE documents DROP CONSTRAINT IF EXISTS documents_status_check;
ALTER TABLE documents ADD CONSTRAINT documents_status_check
    CHECK (status IN ('uploaded', 'extracted', 'needs_review', 'registered', 'failed', 'rejected'));
ALTER TABLE documents ADD COLUMN IF NOT EXISTS corrected jsonb;    -- reviewer's version; extraction stays as the model wrote it
ALTER TABLE documents ADD COLUMN IF NOT EXISTS review_note text;
