from urllib.parse import quote

import httpx

from invoice_pipeline.schema import Invoice


class ErpError(Exception):
    pass


class ErpClient:
    """`http` carries the base URL; tests pass FastAPI's TestClient, production an httpx.Client."""

    def __init__(self, http: httpx.Client):
        self.http = http

    def find_supplier(self, registration_number: str) -> str | None:
        r = self.http.get(f"/suppliers/{quote(registration_number, safe='')}")
        if r.status_code == 404:
            return None
        if r.is_error:
            raise ErpError(f"{r.status_code}: {r.text}")
        return r.json()["name"]

    def register(self, inv: Invoice, idempotency_key: str) -> str:
        r = self.http.post("/invoices", json=inv.model_dump(mode="json"),
                           headers={"Idempotency-Key": idempotency_key})
        if r.is_error:
            raise ErpError(f"{r.status_code}: {r.text}")
        return r.json()["invoice_id"]
