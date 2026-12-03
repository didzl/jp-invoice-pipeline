from urllib.parse import quote

import httpx

from invoice_pipeline.schema import Invoice
from invoice_pipeline.validate import Supplier


class ErpError(Exception):
    pass


class ErpClient:
    """`http` carries the base URL; tests pass FastAPI's TestClient, production an httpx.Client."""

    def __init__(self, http: httpx.Client):
        self.http = http

    def _send(self, method: str, url: str, **kwargs) -> httpx.Response:
        # An unreachable ERP (refused, timed out) is the same failure to callers as an ERP error status.
        try:
            return self.http.request(method, url, **kwargs)
        except httpx.HTTPError as e:
            raise ErpError(f"{type(e).__name__}: {e}") from e

    def find_supplier(self, registration_number: str) -> Supplier | None:
        r = self._send("GET", f"/suppliers/{quote(registration_number, safe='')}")
        if r.status_code == 404:
            return None
        if r.is_error:
            raise ErpError(f"{r.status_code}: {r.text}")
        body = r.json()
        return Supplier(body["name"], body.get("tax_rounding"))

    def register(self, inv: Invoice, idempotency_key: str) -> str:
        r = self._send("POST", "/invoices", json=inv.model_dump(mode="json"),
                       headers={"Idempotency-Key": idempotency_key})
        if r.is_error:
            raise ErpError(f"{r.status_code}: {r.text}")
        return r.json()["invoice_id"]
