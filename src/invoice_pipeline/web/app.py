"""Run: uv run uvicorn invoice_pipeline.web.app:app --port 8000   (local demo, no authentication)"""

import os
from collections.abc import Callable
from contextlib import asynccontextmanager
from datetime import date
from pathlib import Path
from urllib.parse import urlparse
from typing import Annotated

import httpx
import psycopg
from fastapi import FastAPI, Form, HTTPException, Request, UploadFile
from fastapi.responses import PlainTextResponse, RedirectResponse, Response
from fastapi.templating import Jinja2Templates
from pydantic import ValidationError

from invoice_pipeline import review, store
from invoice_pipeline.erp_client import ErpClient, ErpError
from invoice_pipeline.schema import Invoice, TaxLine

STATES = ("uploaded", "extracted", "needs_review", "registered", "failed", "rejected")
MAX_UPLOAD_BYTES = 20 * 1024 * 1024  # per request; Starlette spools the whole body before a handler runs
_INT_FIELDS = ("total_amount", "tax8_taxable", "tax8_tax", "tax10_taxable", "tax10_tax")
templates = Jinja2Templates(directory=Path(__file__).parent / "templates")


class FormError(ValueError):
    def __init__(self, field: str):
        super().__init__(field)
        self.field = field


def form_values(inv: Invoice) -> dict[str, str]:
    """Invoice -> the nine form fields as strings, without normalizing what the reviewer will see."""
    by_rate = {t.rate: t for t in inv.tax_lines}
    values = {
        "issuer_name": inv.issuer_name, "registration_number": inv.registration_number or "",
        "issue_date": inv.issue_date.isoformat(), "due_date": inv.due_date.isoformat() if inv.due_date else "",
        "total_amount": str(inv.total_amount),
    }
    for rate in (8, 10):
        t = by_rate.get(rate)
        values[f"tax{rate}_taxable"] = str(t.taxable_amount) if t else ""
        values[f"tax{rate}_tax"] = str(t.tax_amount) if t else ""
    return values


def invoice_from_form(values: dict[str, str]) -> Invoice:
    """Parse the review form. Raises FormError naming the first field that does not parse."""
    v = {k: (values.get(k) or "").strip() for k in
         ("issuer_name", "registration_number", "issue_date", "due_date", *_INT_FIELDS)}
    nums: dict[str, int | None] = {}
    for k in _INT_FIELDS:
        try:
            nums[k] = int(v[k].replace(",", "")) if v[k] else None
        except ValueError:
            raise FormError(k) from None
    dates: dict[str, date | None] = {}
    for k in ("issue_date", "due_date"):
        try:
            dates[k] = date.fromisoformat(v[k]) if v[k] else None
        except ValueError:
            raise FormError(k) from None
    lines = [
        TaxLine(rate=rate, taxable_amount=nums[f"tax{rate}_taxable"] or 0, tax_amount=nums[f"tax{rate}_tax"] or 0)
        for rate in (8, 10)
        if nums[f"tax{rate}_taxable"] is not None or nums[f"tax{rate}_tax"] is not None
    ]
    try:
        return Invoice(issuer_name=v["issuer_name"], registration_number=v["registration_number"] or None,
                       issue_date=dates["issue_date"], due_date=dates["due_date"],
                       total_amount=nums["total_amount"], tax_lines=lines)
    except ValidationError as e:
        raise FormError(str(e.errors()[0]["loc"][0])) from None


def create_app(connect: Callable[[], psycopg.Connection], erp) -> FastAPI:
    @asynccontextmanager
    async def lifespan(_: FastAPI):
        with connect() as conn:
            store.migrate(conn)
        yield

    api = FastAPI(title="Invoice review", lifespan=lifespan)

    @api.middleware("http")
    async def guard(request: Request, call_next):
        if request.method not in ("GET", "HEAD", "OPTIONS"):
            origin = request.headers.get("origin")
            # No Origin (curl, tests) is allowed; browsers always send it on POST, so CSRF stays blocked.
            if origin is not None and urlparse(origin).netloc != request.headers.get("host"):
                return PlainTextResponse("cross-origin request refused", status_code=403)
            length = request.headers.get("content-length")
            if length is None and request.url.path == "/upload":
                return PlainTextResponse("Content-Length required", status_code=411)
            if length is not None and int(length) > MAX_UPLOAD_BYTES:
                return PlainTextResponse("request too large", status_code=413)
        return await call_next(request)

    def _doc(conn, doc_id: int) -> dict:
        row = conn.execute("SELECT * FROM documents WHERE id = %s", (doc_id,)).fetchone()
        if row is None:
            raise HTTPException(404, "document not found")
        return row

    def _panel_context(row: dict, *, values=None, failures=None, message=None, error=None) -> dict:
        if values is None and (row["corrected"] or row["extraction"]):
            values = form_values(review.current_invoice(row))
        return {"doc": row, "values": values or {}, "failures": (row["failures"] or []) if failures is None else failures,
                "message": message, "error": error}

    def _panel(request: Request, row: dict, status_code: int = 200, **kw):
        return templates.TemplateResponse(request, "_review_panel.html", _panel_context(row, **kw),
                                          status_code=status_code)

    @api.get("/")
    def index(request: Request, status: str | None = None):
        with connect() as conn:
            counts = store.status_counts(conn)
            docs = conn.execute(
                "SELECT id, filename, status, erp_invoice_id, updated_at FROM documents"
                " WHERE %(s)s::text IS NULL OR status = %(s)s ORDER BY id DESC LIMIT 200",
                {"s": status},
            ).fetchall()
        return templates.TemplateResponse(
            request, "index.html", {"counts": counts, "docs": docs, "status": status, "states": STATES})

    @api.post("/upload")
    async def upload(files: list[UploadFile]):
        blobs = [(f.filename or "upload.pdf", await f.read()) for f in files]
        bad = [name for name, data in blobs if not data.startswith(b"%PDF-")]
        if bad:
            raise HTTPException(400, f"not a PDF: {', '.join(bad)}")
        with connect() as conn:
            for name, data in blobs:
                store.insert_document(conn, name, data)
        return RedirectResponse("/", status_code=303)

    @api.get("/documents/{doc_id}")
    def document(request: Request, doc_id: int):
        with connect() as conn:
            row = _doc(conn, doc_id)
        return templates.TemplateResponse(request, "document.html", _panel_context(row))

    @api.get("/documents/{doc_id}/pdf")
    def pdf(doc_id: int):
        with connect() as conn:
            return Response(_doc(conn, doc_id)["pdf"], media_type="application/pdf")

    @api.post("/documents/{doc_id}/approve")
    async def approve(request: Request, doc_id: int):
        values = {k: str(v) for k, v in (await request.form()).items()}
        with connect() as conn:
            row = _doc(conn, doc_id)
            try:
                inv = invoice_from_form(values)
            except FormError as e:
                return _panel(request, row, values=values, error=f"Invalid input: {e.field}",
                              status_code=422)
            try:
                failures = review.approve(conn, doc_id, inv, erp)
            except review.NotReviewable as e:
                return _panel(request, row, error=f"Already {e}", status_code=409)
            except ErpError:
                return _panel(request, row, values=values, error="ERP unavailable, try again", status_code=502)
            row = _doc(conn, doc_id)
        if failures:
            return _panel(request, row, values=values,
                          failures=[{"rule": f.rule, "detail": f.detail} for f in failures])
        return _panel(request, row, message=f"Registered as {row['erp_invoice_id']}")

    @api.post("/documents/{doc_id}/reject")
    def reject(request: Request, doc_id: int, note: Annotated[str, Form()] = ""):
        with connect() as conn:
            try:
                review.reject(conn, doc_id, note)
            except review.NotReviewable as e:
                return _panel(request, _doc(conn, doc_id), error=f"Already {e}", status_code=409)
            row = _doc(conn, doc_id)
        return _panel(request, row, message="Rejected")

    return api


app = create_app(store.connect, ErpClient(httpx.Client(base_url=os.environ.get("ERP_URL", "http://localhost:8001"))))
