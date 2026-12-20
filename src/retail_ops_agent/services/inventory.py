"""Read-only POS queries.

This layer holds the business logic and knows nothing about MCP, so the same functions can back the
MCP server, a REST API, or scheduled agents.
"""

from datetime import datetime, timedelta
from typing import Literal

from pydantic import BaseModel, computed_field
from sqlalchemy import Select, distinct, func, or_, select
from sqlalchemy.orm import Session, joinedload

from retail_ops_agent.db.models import Product, Sale, SaleItem, Supplier

VELOCITY_WINDOW_DAYS = 30


def _money(cents: int | None) -> float:
    return round((cents or 0) / 100, 2)


class ProductInfo(BaseModel):
    sku: str
    name: str
    category: str
    unit: str
    price: float
    cost: float
    margin_pct: float
    stock_qty: int
    reorder_level: int
    supplier: str


class LowStockItem(BaseModel):
    sku: str
    name: str
    category: str
    stock_qty: int
    reorder_level: int
    avg_daily_units_sold: float
    days_of_stock_left: float | None
    supplier: str
    supplier_lead_time_days: int
    stockout_risk: bool
    """True when current stock will run out before a new order could arrive."""


class SalesBucket(BaseModel):
    key: str
    revenue: float
    units_sold: int
    transactions: int


class SalesSummary(BaseModel):
    period_start: datetime
    period_end: datetime
    currency: str
    revenue: float
    gross_profit: float
    transactions: int
    units_sold: int
    avg_basket_value: float
    breakdown: list[SalesBucket]


class TopProduct(BaseModel):
    sku: str
    name: str
    category: str
    units_sold: int
    revenue: float


class SupplierInfo(BaseModel):
    name: str
    email: str
    phone: str
    lead_time_days: int
    product_count: int


def _product_info(p: Product) -> ProductInfo:
    margin = (p.price_cents - p.cost_cents) / p.price_cents * 100 if p.price_cents else 0.0
    return ProductInfo(
        sku=p.sku,
        name=p.name,
        category=p.category,
        unit=p.unit,
        price=_money(p.price_cents),
        cost=_money(p.cost_cents),
        margin_pct=round(margin, 1),
        stock_qty=p.stock_qty,
        reorder_level=p.reorder_level,
        supplier=p.supplier.name,
    )


def search_products(
    session: Session, query: str = "", category: str | None = None, limit: int = 20
) -> list[ProductInfo]:
    stmt = select(Product).options(joinedload(Product.supplier)).order_by(Product.name).limit(limit)
    if query:
        pattern = f"%{query}%"
        stmt = stmt.where(or_(Product.name.ilike(pattern), Product.sku.ilike(pattern)))
    if category:
        stmt = stmt.where(Product.category.ilike(category))
    return [_product_info(p) for p in session.scalars(stmt)]


def get_product(session: Session, sku: str) -> ProductInfo | None:
    stmt = select(Product).options(joinedload(Product.supplier)).where(Product.sku.ilike(sku))
    product = session.scalars(stmt).first()
    return _product_info(product) if product else None


def list_categories(session: Session) -> list[str]:
    return list(session.scalars(select(Product.category).distinct().order_by(Product.category)))


def _units_sold_since(session: Session, since: datetime) -> dict[int, int]:
    stmt = (
        select(SaleItem.product_id, func.sum(SaleItem.quantity))
        .join(Sale)
        .where(Sale.sold_at >= since)
        .group_by(SaleItem.product_id)
    )
    return {product_id: int(units) for product_id, units in session.execute(stmt)}


def list_low_stock(session: Session, limit: int = 20, now: datetime | None = None) -> list[LowStockItem]:
    """Products at or below their reorder level, most urgent first."""
    now = now or datetime.now()
    units = _units_sold_since(session, now - timedelta(days=VELOCITY_WINDOW_DAYS))
    stmt = (
        select(Product)
        .options(joinedload(Product.supplier))
        .where(Product.stock_qty <= Product.reorder_level)
    )
    items = []
    for p in session.scalars(stmt):
        velocity = units.get(p.id, 0) / VELOCITY_WINDOW_DAYS
        days_left = round(p.stock_qty / velocity, 1) if velocity else None
        items.append(
            LowStockItem(
                sku=p.sku,
                name=p.name,
                category=p.category,
                stock_qty=p.stock_qty,
                reorder_level=p.reorder_level,
                avg_daily_units_sold=round(velocity, 2),
                days_of_stock_left=days_left,
                supplier=p.supplier.name,
                supplier_lead_time_days=p.supplier.lead_time_days,
                stockout_risk=days_left is not None and days_left <= p.supplier.lead_time_days,
            )
        )
    items.sort(key=lambda i: (i.days_of_stock_left is None, i.days_of_stock_left or 0.0))
    return items[:limit]


def _window(days: int, now: datetime | None) -> tuple[datetime, datetime]:
    """From midnight `days` days ago until now, so days=1 covers all of yesterday plus today so far."""
    until = now or datetime.now()
    since = (until - timedelta(days=days)).replace(hour=0, minute=0, second=0, microsecond=0)
    return since, until


def _sales_query(since: datetime, until: datetime) -> Select:
    return (
        select()
        .select_from(SaleItem)
        .join(Sale)
        .join(Product)
        .where(Sale.sold_at >= since, Sale.sold_at < until)
    )


class PeriodTotals(BaseModel):
    revenue: float
    gross_profit: float
    transactions: int
    units_sold: int

    @computed_field
    @property
    def avg_basket_value(self) -> float:
        return round(self.revenue / self.transactions, 2) if self.transactions else 0.0


def period_totals(session: Session, since: datetime, until: datetime) -> PeriodTotals:
    """Sales totals for sales made in [since, until)."""
    stmt = _sales_query(since, until).add_columns(
        func.sum(SaleItem.quantity * SaleItem.unit_price_cents),
        func.sum(SaleItem.quantity * (SaleItem.unit_price_cents - Product.cost_cents)),
        func.count(distinct(Sale.id)),
        func.sum(SaleItem.quantity),
    )
    revenue, profit, transactions, units = session.execute(stmt).one()
    return PeriodTotals(
        revenue=_money(revenue),
        gross_profit=_money(profit),
        transactions=int(transactions or 0),
        units_sold=int(units or 0),
    )


def sales_summary(
    session: Session,
    days: int = 7,
    group_by: Literal["day", "category", "payment_method"] = "day",
    currency: str = "USD",
    now: datetime | None = None,
) -> SalesSummary:
    since, until = _window(days, now)
    totals = period_totals(session, since, until)

    revenue = func.sum(SaleItem.quantity * SaleItem.unit_price_cents)
    units = func.sum(SaleItem.quantity)
    transactions = func.count(distinct(Sale.id))

    group_col = {
        "day": func.date(Sale.sold_at),
        "category": Product.category,
        "payment_method": Sale.payment_method,
    }[group_by]
    breakdown_stmt = (
        _sales_query(since, until)
        .add_columns(group_col.label("key"), revenue, units, transactions)
        .group_by(group_col)
        .order_by(group_col if group_by == "day" else revenue.desc())
    )
    breakdown = [
        SalesBucket(key=str(key), revenue=_money(rev), units_sold=int(u), transactions=int(tx))
        for key, rev, u, tx in session.execute(breakdown_stmt)
    ]

    return SalesSummary(
        period_start=since.replace(microsecond=0),
        period_end=until.replace(microsecond=0),
        currency=currency,
        revenue=totals.revenue,
        gross_profit=totals.gross_profit,
        transactions=totals.transactions,
        units_sold=totals.units_sold,
        avg_basket_value=totals.avg_basket_value,
        breakdown=breakdown,
    )


def top_products(
    session: Session,
    days: int = 30,
    limit: int = 10,
    rank_by: Literal["revenue", "units"] = "revenue",
    now: datetime | None = None,
) -> list[TopProduct]:
    since, until = _window(days, now)
    revenue = func.sum(SaleItem.quantity * SaleItem.unit_price_cents)
    units = func.sum(SaleItem.quantity)
    stmt = (
        _sales_query(since, until)
        .add_columns(Product.sku, Product.name, Product.category, units, revenue)
        .group_by(Product.id)
        .order_by((revenue if rank_by == "revenue" else units).desc())
        .limit(limit)
    )
    return [
        TopProduct(sku=sku, name=name, category=cat, units_sold=int(u), revenue=_money(rev))
        for sku, name, cat, u, rev in session.execute(stmt)
    ]


def list_suppliers(session: Session) -> list[SupplierInfo]:
    stmt = (
        select(Supplier, func.count(Product.id))
        .outerjoin(Product)
        .group_by(Supplier.id)
        .order_by(Supplier.name)
    )
    return [
        SupplierInfo(
            name=s.name, email=s.email, phone=s.phone, lead_time_days=s.lead_time_days, product_count=count
        )
        for s, count in session.execute(stmt)
    ]
