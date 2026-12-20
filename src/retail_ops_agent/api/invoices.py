"""Invoice endpoints: upload, review, edit lines, approve or reject, and serve the original file."""

from pathlib import Path
from typing import Annotated, Any

from fastapi import APIRouter, File, HTTPException, Request, UploadFile
from fastapi.responses import FileResponse
from pydantic import BaseModel, Field
from sqlalchemy import or_, select
from sqlalchemy.orm import joinedload

from retail_ops_agent.config import Settings
from retail_ops_agent.db.models import Product
from retail_ops_agent.invoices import service
from retail_ops_agent.invoices.extract import MAX_FILE_BYTES, InvoiceExtractor, OpenAIInvoiceExtractor


class LineUpdate(BaseModel):
    product_id: int | None = None
    clear_product: bool = False
    ignored: bool | None = None
    quantity: float | None = Field(default=None, gt=0)


class ReviewDecision(BaseModel):
    note: str | None = Field(default=None, max_length=500)


def build_router(settings: Settings, extractor: InvoiceExtractor | None, storage_dir: Path) -> APIRouter:
    router = APIRouter(prefix="/api", tags=["invoices"])
    state: dict[str, InvoiceExtractor] = {}

    def get_extractor() -> InvoiceExtractor:
        if extractor is not None:
            return extractor
        if not settings.openai_api_key:
            raise HTTPException(503, "OPENAI_API_KEY is not set, so invoices can't be read. Add it to .env.")
        if "default" not in state:
            state["default"] = OpenAIInvoiceExtractor(settings)
        return state["default"]

    def run(fn, *args, **kwargs) -> Any:
        """Call a service function, turning its errors into HTTP responses."""
        try:
            return fn(*args, **kwargs)
        except service.InvoiceError as exc:
            raise HTTPException(exc.status_code, str(exc)) from exc

    @router.post("/invoices", status_code=201)
    async def upload_invoice(request: Request, file: Annotated[UploadFile, File()]) -> dict[str, Any]:
        """Read an invoice with the model, match it to the catalog and save it for review."""
        content = await file.read(MAX_FILE_BYTES + 1)
        media_type = (file.content_type or "").split(";")[0]
        run(service.validate_upload, content, media_type)
        ex = get_extractor()
        try:
            invoice_id = await service.ingest(
                request.app.state.db, ex, content, media_type, file.filename or "invoice", storage_dir
            )
        except service.InvoiceError as exc:
            raise HTTPException(exc.status_code, str(exc)) from exc
        except Exception as exc:
            raise HTTPException(502, f"Couldn't read the invoice: {exc}") from exc
        with request.app.state.db() as session:
            return service.invoice_detail(service.get_invoice(session, invoice_id))

    @router.get("/invoices")
    def list_invoices(request: Request, status: str | None = None) -> dict[str, Any]:
        with request.app.state.db() as session:
            return {
                "counts": service.status_counts(session),
                "invoices": [service.invoice_summary(i) for i in service.list_invoices(session, status)],
            }

    @router.get("/invoices/{invoice_id}")
    def get_invoice(invoice_id: int, request: Request) -> dict[str, Any]:
        with request.app.state.db() as session:
            return service.invoice_detail(run(service.get_invoice, session, invoice_id))

    @router.get("/invoices/{invoice_id}/file")
    def invoice_file(invoice_id: int, request: Request) -> FileResponse:
        with request.app.state.db() as session:
            invoice = run(service.get_invoice, session, invoice_id)
            path = Path(invoice.stored_path)
            if not path.is_file():
                raise HTTPException(404, "The original file is no longer available.")
            return FileResponse(
                path,
                media_type=invoice.media_type,
                headers={"Content-Disposition": f'inline; filename="{Path(invoice.file_name).name}"'},
            )

    @router.patch("/invoices/{invoice_id}/lines/{line_id}")
    def update_line(invoice_id: int, line_id: int, body: LineUpdate, request: Request) -> dict[str, Any]:
        with request.app.state.db() as session:
            invoice = run(
                service.update_line,
                session,
                invoice_id,
                line_id,
                product_id=body.product_id,
                clear_product=body.clear_product,
                ignored=body.ignored,
                quantity=body.quantity,
            )
            return service.invoice_detail(invoice)

    @router.post("/invoices/{invoice_id}/approve")
    def approve(invoice_id: int, body: ReviewDecision, request: Request) -> dict[str, Any]:
        with request.app.state.db() as session:
            return service.invoice_detail(run(service.approve, session, invoice_id, body.note))

    @router.post("/invoices/{invoice_id}/reject")
    def reject(invoice_id: int, body: ReviewDecision, request: Request) -> dict[str, Any]:
        with request.app.state.db() as session:
            return service.invoice_detail(run(service.reject, session, invoice_id, body.note))

    @router.get("/products")
    def search_products(request: Request, q: str = "", limit: int = 20) -> list[dict[str, Any]]:
        """Product search for choosing a match by hand (includes the id the line update needs)."""
        pattern = f"%{q.strip()}%"
        stmt = (
            select(Product)
            .options(joinedload(Product.supplier))
            .where(or_(Product.name.ilike(pattern), Product.sku.ilike(pattern)))
            .order_by(Product.name)
            .limit(min(max(limit, 1), 50))
        )
        with request.app.state.db() as session:
            return [
                {
                    "id": p.id,
                    "sku": p.sku,
                    "name": p.name,
                    "category": p.category,
                    "stock_qty": p.stock_qty,
                    "supplier": p.supplier.name,
                }
                for p in session.scalars(stmt)
            ]

    return router
