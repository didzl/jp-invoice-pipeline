"""Queue worker: python -m invoice_pipeline.worker [--once] [--poll 2.0] [--model claude-haiku-5-5]

Two stages, each claimed with FOR UPDATE SKIP LOCKED so several workers can run side by side:
  A  uploaded  -> extracted                  (paid LLM call; result persisted before anything else)
  B  extracted -> registered | needs_review  (rules, then ERP registration with an idempotency key)
"""

import argparse
import os
import tempfile
import time
from collections.abc import Callable
from dataclasses import dataclass
from pathlib import Path

import anthropic
import httpx
import psycopg
from psycopg.types.json import Jsonb

from invoice_pipeline import store
from invoice_pipeline.env import load_dotenv
from invoice_pipeline.erp_client import ErpClient
from invoice_pipeline.extract import Extraction, extract_from_text
from invoice_pipeline.normalize import normalize_text
from invoice_pipeline.ocr import TesseractEngine
from invoice_pipeline.pricing import PRICES, cost_usd
from invoice_pipeline.schema import Invoice
from invoice_pipeline.text_source import get_text
from invoice_pipeline.validate import RuleFailure, validate

MAX_ATTEMPTS = 3
RETRY_DELAYS_S = (10, 60)  # wait after failed attempt 1 and 2; attempt 3 failing -> failed


@dataclass
class WorkerDeps:
    extract: Callable[[Path], Extraction]
    erp: ErpClient  # anything with find_supplier / register


def claim(conn: psycopg.Connection) -> dict | None:
    """Lock the oldest due document. The lock lasts until the caller's transaction ends."""
    return conn.execute(
        "SELECT id, status, sha256, pdf, extraction, attempts FROM documents"
        " WHERE status IN ('uploaded', 'extracted') AND next_attempt_at <= now()"
        " ORDER BY id LIMIT 1 FOR UPDATE SKIP LOCKED"
    ).fetchone()


def _stage_a(conn, doc: dict, deps: WorkerDeps) -> None:
    with tempfile.TemporaryDirectory() as tmp:
        path = Path(tmp) / f"{doc['id']}.pdf"
        path.write_bytes(doc["pdf"])
        ex = deps.extract(path)
    extraction = {
        "invoice": ex.invoice.model_dump(mode="json"),
        "model": ex.model,
        "input_tokens": ex.input_tokens,
        "output_tokens": ex.output_tokens,
        "cost_usd": cost_usd(ex.model, ex.input_tokens, ex.output_tokens),
    }
    conn.execute(
        "UPDATE documents SET status = 'extracted', extraction = %s, attempts = 0, last_error = NULL,"
        " updated_at = now() WHERE id = %s",
        (Jsonb(extraction), doc["id"]),
    )


def settle(conn, doc_id: int, sha256: str, inv: Invoice, erp) -> list[RuleFailure]:
    """Validate, then register or park for review. Shared by the worker (stage B) and human approval."""
    # Rules and ERP must see the same number: OCR noise like "Ｔ1234 5678..." passes the rules once normalized.
    inv = inv.model_copy(update={"registration_number": normalize_text(inv.registration_number)})
    failures = validate(inv, erp.find_supplier)
    if failures:
        conn.execute(
            "UPDATE documents SET status = 'needs_review', failures = %s, updated_at = now() WHERE id = %s",
            (Jsonb([{"rule": f.rule, "detail": f.detail} for f in failures]), doc_id),
        )
        return failures
    # Same key on every retry: if ERP registered but our commit failed, the retry replays, not duplicates.
    erp_id = erp.register(inv, f"invoice-{sha256}")
    conn.execute(
        "UPDATE documents SET status = 'registered', erp_invoice_id = %s, failures = NULL, last_error = NULL,"
        " updated_at = now() WHERE id = %s",
        (erp_id, doc_id),
    )
    return []


def _stage_b(conn, doc: dict, deps: WorkerDeps) -> None:
    settle(conn, doc["id"], doc["sha256"], Invoice.model_validate(doc["extraction"]["invoice"]), deps.erp)


def process_one(conn: psycopg.Connection, deps: WorkerDeps) -> int | None:
    """Run one stage for the oldest due document and commit. None when nothing is due."""
    # shortcut: the row lock is held for the whole stage, so a hard crash rolls back and the doc is
    # simply reclaimed without counting an attempt; add a processing state with a lease if crashes become common.
    with conn.transaction():
        doc = claim(conn)
        if doc is None:
            return None
        stage = _stage_a if doc["status"] == "uploaded" else _stage_b
        try:
            with conn.transaction():  # savepoint: a failed stage leaves no partial writes
                stage(conn, doc, deps)
        except Exception as e:  # noqa: BLE001 — any stage error is retried, then parked as failed
            attempts = doc["attempts"] + 1
            error = f"{type(e).__name__}: {e}"
            if attempts >= MAX_ATTEMPTS:
                conn.execute(
                    "UPDATE documents SET status = 'failed', attempts = %s, last_error = %s,"
                    " updated_at = now() WHERE id = %s",
                    (attempts, error, doc["id"]),
                )
            else:
                conn.execute(
                    "UPDATE documents SET attempts = %s, last_error = %s,"
                    " next_attempt_at = now() + make_interval(secs => %s), updated_at = now() WHERE id = %s",
                    (attempts, error, RETRY_DELAYS_S[attempts - 1], doc["id"]),
                )
        return doc["id"]


def run(deps: WorkerDeps, *, once: bool, poll: float, connect: Callable[[], psycopg.Connection] = store.connect) -> None:
    """Process documents until the queue is empty (once) or forever. A dropped DB connection is reopened."""
    conn = None
    while True:
        try:
            if conn is None:
                conn = connect()
            doc_id = process_one(conn, deps)
        except psycopg.OperationalError as e:
            # The claimed row's lock dies with the connection, so the document is simply reclaimed later.
            print(f"database unavailable, retrying in {poll}s: {e}", flush=True)
            if conn is not None:
                conn.close()
            conn = None
            time.sleep(poll)
            continue
        if doc_id is not None:
            print(f"processed {doc_id}", flush=True)
        elif once:
            print(store.status_counts(conn))
            conn.close()
            return
        else:
            time.sleep(poll)


def main(argv: list[str] | None = None) -> None:
    ap = argparse.ArgumentParser()
    ap.add_argument("--once", action="store_true", help="drain the queue, then exit")
    ap.add_argument("--poll", type=float, default=2.0)
    ap.add_argument("--model", choices=list(PRICES), default="claude-haiku-5-5")
    args = ap.parse_args(argv)

    load_dotenv()
    client, ocr = anthropic.Anthropic(), TesseractEngine()
    deps = WorkerDeps(
        extract=lambda pdf: extract_from_text(get_text(pdf, ocr).text, client, args.model),
        erp=ErpClient(httpx.Client(base_url=os.environ.get("ERP_URL", "http://localhost:8001"))),
    )
    with store.connect() as conn:
        store.migrate(conn)
    run(deps, once=args.once, poll=args.poll)


if __name__ == "__main__":
    main()
