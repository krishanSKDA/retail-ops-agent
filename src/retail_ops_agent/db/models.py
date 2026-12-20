"""POS data model. Money is stored as integer cents to avoid floating-point rounding errors."""

from datetime import date, datetime
from typing import Any

from sqlalchemy import JSON, ForeignKey, String, UniqueConstraint
from sqlalchemy.orm import DeclarativeBase, Mapped, mapped_column, relationship


class Base(DeclarativeBase):
    pass


class Supplier(Base):
    __tablename__ = "suppliers"

    id: Mapped[int] = mapped_column(primary_key=True)
    name: Mapped[str] = mapped_column(String(120), unique=True)
    email: Mapped[str] = mapped_column(String(120))
    phone: Mapped[str] = mapped_column(String(40))
    lead_time_days: Mapped[int]

    products: Mapped[list["Product"]] = relationship(back_populates="supplier")


class Product(Base):
    __tablename__ = "products"

    id: Mapped[int] = mapped_column(primary_key=True)
    sku: Mapped[str] = mapped_column(String(40), unique=True, index=True)
    name: Mapped[str] = mapped_column(String(160), index=True)
    category: Mapped[str] = mapped_column(String(60), index=True)
    unit: Mapped[str] = mapped_column(String(20))
    cost_cents: Mapped[int]
    price_cents: Mapped[int]
    stock_qty: Mapped[int]
    reorder_level: Mapped[int]
    supplier_id: Mapped[int] = mapped_column(ForeignKey("suppliers.id"))

    supplier: Mapped[Supplier] = relationship(back_populates="products")


class Sale(Base):
    __tablename__ = "sales"

    id: Mapped[int] = mapped_column(primary_key=True)
    sold_at: Mapped[datetime] = mapped_column(index=True)
    payment_method: Mapped[str] = mapped_column(String(20))

    items: Mapped[list["SaleItem"]] = relationship(back_populates="sale", cascade="all, delete-orphan")


class SaleItem(Base):
    __tablename__ = "sale_items"

    id: Mapped[int] = mapped_column(primary_key=True)
    sale_id: Mapped[int] = mapped_column(ForeignKey("sales.id"), index=True)
    product_id: Mapped[int] = mapped_column(ForeignKey("products.id"), index=True)
    quantity: Mapped[int]
    unit_price_cents: Mapped[int]

    sale: Mapped[Sale] = relationship(back_populates="items")
    product: Mapped[Product] = relationship()


# ---------- Supplier invoices ----------


class Invoice(Base):
    """A supplier invoice read by the model, waiting for (or past) human review."""

    __tablename__ = "invoices"

    id: Mapped[int] = mapped_column(primary_key=True)
    created_at: Mapped[datetime] = mapped_column(index=True)
    status: Mapped[str] = mapped_column(String(20), index=True)  # needs_review | approved | rejected
    file_name: Mapped[str] = mapped_column(String(255))
    stored_path: Mapped[str] = mapped_column(String(500))
    media_type: Mapped[str] = mapped_column(String(60))

    printed_supplier: Mapped[str] = mapped_column(String(200))
    supplier_id: Mapped[int | None] = mapped_column(ForeignKey("suppliers.id"), index=True)
    supplier_confidence: Mapped[float]
    invoice_number: Mapped[str] = mapped_column(String(80), index=True)
    invoice_date: Mapped[date | None]
    currency: Mapped[str | None] = mapped_column(String(3))
    subtotal_cents: Mapped[int | None]
    tax_cents: Mapped[int | None]
    total_cents: Mapped[int]
    issues: Mapped[list[dict[str, Any]]] = mapped_column(JSON, default=list)

    model: Mapped[str] = mapped_column(String(80))
    input_tokens: Mapped[int]
    output_tokens: Mapped[int]
    extraction_ms: Mapped[int]
    raw_extraction: Mapped[dict[str, Any]] = mapped_column(JSON)

    reviewed_at: Mapped[datetime | None]
    review_note: Mapped[str | None] = mapped_column(String(500))

    supplier: Mapped[Supplier | None] = relationship()
    lines: Mapped[list["InvoiceLine"]] = relationship(
        back_populates="invoice", cascade="all, delete-orphan", order_by="InvoiceLine.position"
    )


class InvoiceLine(Base):
    __tablename__ = "invoice_lines"

    id: Mapped[int] = mapped_column(primary_key=True)
    invoice_id: Mapped[int] = mapped_column(ForeignKey("invoices.id"), index=True)
    position: Mapped[int]
    description: Mapped[str] = mapped_column(String(300))
    supplier_code: Mapped[str | None] = mapped_column(String(80))
    quantity: Mapped[float]
    unit_price_cents: Mapped[int]
    line_total_cents: Mapped[int]

    product_id: Mapped[int | None] = mapped_column(ForeignKey("products.id"))
    match_confidence: Mapped[float]
    match_method: Mapped[str] = mapped_column(String(20))  # alias | sku | name | manual | none
    match_status: Mapped[str] = mapped_column(String(20))  # matched | suggested | unmatched
    alternatives: Mapped[list[dict[str, Any]]] = mapped_column(JSON, default=list)
    ignored: Mapped[bool] = mapped_column(default=False)  # e.g. delivery charges: not stock

    invoice: Mapped[Invoice] = relationship(back_populates="lines")
    product: Mapped[Product | None] = relationship()


class ProductAlias(Base):
    """Learned from approvals: this supplier's code or description means this product."""

    __tablename__ = "product_aliases"
    __table_args__ = (UniqueConstraint("supplier_id", "key"),)

    id: Mapped[int] = mapped_column(primary_key=True)
    supplier_id: Mapped[int | None] = mapped_column(ForeignKey("suppliers.id"))
    key: Mapped[str] = mapped_column(String(300))
    product_id: Mapped[int] = mapped_column(ForeignKey("products.id"))
    created_at: Mapped[datetime]


class StockMovement(Base):
    """Audit trail for every stock change made by the system."""

    __tablename__ = "stock_movements"

    id: Mapped[int] = mapped_column(primary_key=True)
    created_at: Mapped[datetime] = mapped_column(index=True)
    product_id: Mapped[int] = mapped_column(ForeignKey("products.id"), index=True)
    quantity_change: Mapped[int]
    reason: Mapped[str] = mapped_column(String(40))
    invoice_id: Mapped[int | None] = mapped_column(ForeignKey("invoices.id"))
