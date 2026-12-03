"""Run: SUPPLIERS_PATH=data/synth/suppliers.json uv run uvicorn mock_erp.app:app --port 8001"""

import json
import os
import threading
from pathlib import Path
from typing import Annotated

from fastapi import FastAPI, Header, HTTPException, Response

from invoice_pipeline.schema import Invoice


def create_app(suppliers: list[dict]) -> FastAPI:
    api = FastAPI(title="Mock ERP")
    master = {s["registration_number"]: s for s in suppliers}
    # shortcut: registrations live in memory and are lost on restart, fine for a mock.
    by_key: dict[str, tuple[dict, str]] = {}
    lock = threading.Lock()  # sync endpoints run in a threadpool; check-then-insert must be atomic

    @api.get("/suppliers/{registration_number}")
    def get_supplier(registration_number: str) -> dict:
        if registration_number not in master:
            raise HTTPException(404, "unknown supplier")
        s = master[registration_number]
        return {"registration_number": registration_number, "name": s["name"], "tax_rounding": s.get("tax_rounding")}

    @api.post("/invoices", status_code=201)
    def register(inv: Invoice, response: Response,
                 idempotency_key: Annotated[str | None, Header()] = None) -> dict:
        if not idempotency_key:
            raise HTTPException(400, "Idempotency-Key header is required")
        body = inv.model_dump(mode="json")
        with lock:
            if idempotency_key in by_key:
                seen_body, invoice_id = by_key[idempotency_key]
                if seen_body != body:
                    raise HTTPException(409, "Idempotency-Key reused with a different body")
                response.status_code = 200
                return {"invoice_id": invoice_id}
            if inv.registration_number not in master:
                raise HTTPException(422, "unknown supplier")
            invoice_id = f"ERP-{len(by_key) + 1:06d}"
            by_key[idempotency_key] = (body, invoice_id)
            return {"invoice_id": invoice_id}

    return api


def _load() -> list[dict]:
    path = Path(os.environ.get("SUPPLIERS_PATH", "data/synth/suppliers.json"))
    return json.loads(path.read_text(encoding="utf-8")) if path.exists() else []


app = create_app(_load())
