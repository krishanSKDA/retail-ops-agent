"""Invoice workflow: ingest (extract, match, check, save), review edits, approve or reject.

Approval is the only step that changes stock, and it records a StockMovement per line plus aliases so
the next invoice from the same supplier matches without help.
"""

import uuid
from datetime import date, datetime
from pathlib import Path
from typing import Any

from sqlalchemy import func, select
from sqlalchemy.orm import Session, joinedload, selectinload, sessionmaker

from retail_ops_agent.config import PROJECT_ROOT
from retail_ops_agent.db.models import Invoice, InvoiceLine, Product, ProductAlias, StockMovement

from .checks import compute_issues, has_blocking
from .extract import MAX_FILE_BYTES, SUPPORTED_TYPES, ExtractionResult, InvoiceExtractor
from .matching import alias_key, match_invoice, split_code

DEFAULT_STORAGE = PROJECT_ROOT / "data" / "invoices"
EXTENSIONS = {"application/pdf": ".pdf", "image/png": ".png", "image/jpeg": ".jpg", "image/webp": ".webp"}


class InvoiceError(Exception):
    status_code = 400


class InvoiceNotFound(InvoiceError):
    status_code = 404


class InvoiceConflict(InvoiceError):
    status_code = 409


def _cents(value: float | None) -> int | None:
    return None if value is None else round(value * 100)


def _parse_date(value: str | None) -> date | None:
    if not value:
        return None
    try:
        return date.fromisoformat(value.strip()[:10])
    except ValueError:
        return None


def validate_upload(content: bytes, media_type: str) -> None:
    if media_type not in SUPPORTED_TYPES:
        raise InvoiceError("Upload a PDF, PNG, JPEG or WebP file.")
    if not content:
        raise InvoiceError("The file is empty.")
    if len(content) > MAX_FILE_BYTES:
        raise InvoiceError(f"The file is larger than {MAX_FILE_BYTES // (1024 * 1024)} MB.")


def save_extraction(
    session: Session,
    result: ExtractionResult,
    file_name: str,
    stored_path: str,
    media_type: str,
    now: datetime | None = None,
) -> Invoice:
    """Match an extraction to our catalog, run the checks and store it for review."""
    extracted = result.invoice
    match = match_invoice(session, extracted)
    invoice = Invoice(
        created_at=now or datetime.now(),
        status="needs_review",
        file_name=file_name,
        stored_path=stored_path,
        media_type=media_type,
        printed_supplier=extracted.supplier_name.strip(),
        supplier_id=match.supplier_id,
        supplier_confidence=match.supplier_confidence,
        invoice_number=extracted.invoice_number.strip(),
        invoice_date=_parse_date(extracted.invoice_date),
        currency=(extracted.currency or None),
        subtotal_cents=_cents(extracted.subtotal),
        tax_cents=_cents(extracted.tax),
        total_cents=_cents(extracted.total) or 0,
        issues=[],
        model=result.model,
        input_tokens=result.input_tokens,
        output_tokens=result.output_tokens,
        extraction_ms=result.duration_ms,
        raw_extraction=extracted.model_dump(),
    )
    for position, (line, m) in enumerate(zip(extracted.lines, match.lines, strict=True)):
        code, description = split_code(line)
        invoice.lines.append(
            InvoiceLine(
                position=position,
                description=description,
                supplier_code=code,
                quantity=line.quantity,
                unit_price_cents=_cents(line.unit_price) or 0,
                line_total_cents=_cents(line.line_total) or 0,
                product_id=m.product_id,
                match_confidence=m.confidence,
                match_method=m.method,
                match_status=m.status,
                alternatives=[
                    {"product_id": c.product_id, "sku": c.sku, "name": c.name, "score": c.score}
                    for c in m.alternatives
                ],
                ignored=m.status == "charge",
            )
        )
    session.add(invoice)
    session.flush()
    _refresh_issues(session, invoice)
    session.commit()
    return invoice


async def ingest(
    session_factory: sessionmaker[Session],
    extractor: InvoiceExtractor,
    content: bytes,
    media_type: str,
    file_name: str,
    storage_dir: Path = DEFAULT_STORAGE,
) -> int:
    """Store the uploaded file, read it with the model, and save the invoice for review. Returns its id."""
    validate_upload(content, media_type)
    storage_dir.mkdir(parents=True, exist_ok=True)
    path = storage_dir / f"{uuid.uuid4().hex}{EXTENSIONS[media_type]}"
    path.write_bytes(content)
    try:
        result = await extractor.extract(content, media_type, file_name)
    except Exception:
        path.unlink(missing_ok=True)
        raise
    with session_factory() as session:
        return save_extraction(session, result, file_name, str(path), media_type).id


# ---------- Review ----------


def get_invoice(session: Session, invoice_id: int) -> Invoice:
    invoice = session.scalar(
        select(Invoice)
        .where(Invoice.id == invoice_id)
        .options(
            joinedload(Invoice.supplier),
            selectinload(Invoice.lines).joinedload(InvoiceLine.product).joinedload(Product.supplier),
        )
    )
    if invoice is None:
        raise InvoiceNotFound(f"Invoice {invoice_id} not found.")
    return invoice


def list_invoices(session: Session, status: str | None = None, limit: int = 100) -> list[Invoice]:
    stmt = (
        select(Invoice)
        .options(joinedload(Invoice.supplier), selectinload(Invoice.lines))
        .order_by(Invoice.created_at.desc(), Invoice.id.desc())
        .limit(limit)
    )
    if status:
        stmt = stmt.where(Invoice.status == status)
    return list(session.scalars(stmt))


def status_counts(session: Session) -> dict[str, int]:
    rows = session.execute(select(Invoice.status, func.count()).group_by(Invoice.status))
    return {status: count for status, count in rows}


def _require_open(invoice: Invoice) -> None:
    if invoice.status != "needs_review":
        raise InvoiceConflict(f"This invoice is already {invoice.status.replace('_', ' ')}.")


def _refresh_issues(session: Session, invoice: Invoice) -> None:
    session.flush()
    session.refresh(invoice, ["lines"])
    invoice.issues = compute_issues(session, invoice)


def update_line(
    session: Session,
    invoice_id: int,
    line_id: int,
    *,
    product_id: int | None = None,
    clear_product: bool = False,
    ignored: bool | None = None,
    quantity: float | None = None,
) -> Invoice:
    invoice = get_invoice(session, invoice_id)
    _require_open(invoice)
    line = next((ln for ln in invoice.lines if ln.id == line_id), None)
    if line is None:
        raise InvoiceNotFound(f"Line {line_id} is not on invoice {invoice_id}.")
    if product_id is not None:
        if session.get(Product, product_id) is None:
            raise InvoiceError(f"Product {product_id} doesn't exist.")
        line.product_id = product_id
        line.match_method, line.match_status, line.match_confidence = "manual", "matched", 1.0
        line.ignored = False
    elif clear_product:
        line.product_id = None
        line.match_method, line.match_status, line.match_confidence = "none", "unmatched", 0.0
    if ignored is not None:
        line.ignored = ignored
    if quantity is not None:
        if quantity <= 0:
            raise InvoiceError("Quantity must be greater than zero.")
        line.quantity = quantity
    session.expire(line, ["product"])
    _refresh_issues(session, invoice)
    session.commit()
    return get_invoice(session, invoice_id)


def approve(
    session: Session, invoice_id: int, note: str | None = None, now: datetime | None = None
) -> Invoice:
    """Receive the stock on this invoice. Fails if any blocking issue remains."""
    now = now or datetime.now()
    invoice = get_invoice(session, invoice_id)
    _require_open(invoice)
    _refresh_issues(session, invoice)
    if has_blocking(invoice.issues):
        session.commit()  # keep the refreshed issues
        raise InvoiceConflict("Fix the blocking issues before approving.")

    for line in invoice.lines:
        if line.ignored or line.product_id is None:
            continue
        qty = round(line.quantity)
        product = session.get(Product, line.product_id)
        assert product is not None
        product.stock_qty += qty
        session.add(
            StockMovement(
                created_at=now,
                product_id=product.id,
                quantity_change=qty,
                reason="invoice",
                invoice_id=invoice.id,
            )
        )
        # Remember what this supplier calls the product, unless our own SKU already identifies it.
        if line.match_method in {"name", "manual"}:
            for key in filter(None, [line.supplier_code, line.description]):
                _remember_alias(session, invoice.supplier_id, alias_key(key), product.id, now)

    invoice.status = "approved"
    invoice.reviewed_at = now
    invoice.review_note = note
    session.commit()
    return get_invoice(session, invoice_id)


def _remember_alias(
    session: Session, supplier_id: int | None, key: str, product_id: int, now: datetime
) -> None:
    if not key:
        return
    existing = session.scalar(
        select(ProductAlias).where(ProductAlias.supplier_id == supplier_id, ProductAlias.key == key)
    )
    if existing:
        existing.product_id = product_id
    else:
        session.add(ProductAlias(supplier_id=supplier_id, key=key, product_id=product_id, created_at=now))
    session.flush()


def reject(
    session: Session, invoice_id: int, note: str | None = None, now: datetime | None = None
) -> Invoice:
    invoice = get_invoice(session, invoice_id)
    _require_open(invoice)
    invoice.status = "rejected"
    invoice.reviewed_at = now or datetime.now()
    invoice.review_note = note
    session.commit()
    return get_invoice(session, invoice_id)


# ---------- Serialization ----------


def _money(cents: int | None) -> float | None:
    return None if cents is None else round(cents / 100, 2)


def invoice_summary(invoice: Invoice) -> dict[str, Any]:
    issues = invoice.issues or []
    return {
        "id": invoice.id,
        "created_at": invoice.created_at,
        "status": invoice.status,
        "file_name": invoice.file_name,
        "supplier": invoice.supplier.name if invoice.supplier else None,
        "printed_supplier": invoice.printed_supplier,
        "invoice_number": invoice.invoice_number,
        "invoice_date": invoice.invoice_date,
        "total": _money(invoice.total_cents),
        "currency": invoice.currency,
        "line_count": len(invoice.lines),
        "blocking_count": sum(i["severity"] == "blocking" for i in issues),
        "warning_count": sum(i["severity"] == "warning" for i in issues),
    }


def invoice_detail(invoice: Invoice) -> dict[str, Any]:
    return {
        **invoice_summary(invoice),
        "media_type": invoice.media_type,
        "supplier_id": invoice.supplier_id,
        "supplier_confidence": invoice.supplier_confidence,
        "subtotal": _money(invoice.subtotal_cents),
        "tax": _money(invoice.tax_cents),
        "issues": invoice.issues or [],
        "ready": not invoice.issues,
        "model": invoice.model,
        "input_tokens": invoice.input_tokens,
        "output_tokens": invoice.output_tokens,
        "extraction_ms": invoice.extraction_ms,
        "reviewed_at": invoice.reviewed_at,
        "review_note": invoice.review_note,
        "lines": [
            {
                "id": ln.id,
                "position": ln.position,
                "description": ln.description,
                "supplier_code": ln.supplier_code,
                "quantity": ln.quantity,
                "unit_price": _money(ln.unit_price_cents),
                "line_total": _money(ln.line_total_cents),
                "product": (
                    {
                        "id": ln.product.id,
                        "sku": ln.product.sku,
                        "name": ln.product.name,
                        "stock_qty": ln.product.stock_qty,
                        "cost": _money(ln.product.cost_cents),
                    }
                    if ln.product
                    else None
                ),
                "match_confidence": ln.match_confidence,
                "match_method": ln.match_method,
                "match_status": ln.match_status,
                "alternatives": ln.alternatives or [],
                "ignored": ln.ignored,
            }
            for ln in invoice.lines
        ],
    }
