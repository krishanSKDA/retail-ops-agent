"""Store overview for the dashboard: headline numbers, revenue trend and what needs attention.

Week-over-week comparisons use complete days only (today is still in progress), so "this week" is
the 7 days ending yesterday and "last week" is the 7 days before that.
"""

from datetime import date, datetime, timedelta

from pydantic import BaseModel
from sqlalchemy import func, select
from sqlalchemy.orm import Session

from retail_ops_agent.db.models import Product

from . import inventory
from .inventory import LowStockItem, PeriodTotals, TopProduct


class TrendPoint(BaseModel):
    date: date
    revenue: float
    transactions: int
    partial: bool
    """True for today, which is still in progress."""


class Kpis(BaseModel):
    today: PeriodTotals
    yesterday: PeriodTotals
    last_7_days: PeriodTotals
    previous_7_days: PeriodTotals
    revenue_change_pct: float | None
    """Last 7 complete days vs the 7 days before; None when there is nothing to compare against."""
    low_stock_count: int
    stockout_risk_count: int
    product_count: int
    inventory_value_at_cost: float


class Overview(BaseModel):
    generated_at: datetime
    currency: str
    kpis: Kpis
    revenue_trend: list[TrendPoint]
    top_products: list[TopProduct]
    urgent_stock: list[LowStockItem]


def _midnight(dt: datetime) -> datetime:
    return dt.replace(hour=0, minute=0, second=0, microsecond=0)


def _change_pct(current: float, previous: float) -> float | None:
    return round((current - previous) / previous * 100, 1) if previous else None


def overview(
    session: Session, currency: str = "USD", trend_days: int = 30, now: datetime | None = None
) -> Overview:
    now = (now or datetime.now()).replace(microsecond=0)
    today = _midnight(now)

    last_7 = inventory.period_totals(session, today - timedelta(days=7), today)
    previous_7 = inventory.period_totals(session, today - timedelta(days=14), today - timedelta(days=7))
    low_stock = inventory.list_low_stock(session, limit=100, now=now)
    product_count, stock_value_cents = session.execute(
        select(func.count(Product.id), func.sum(Product.stock_qty * Product.cost_cents))
    ).one()

    kpis = Kpis(
        today=inventory.period_totals(session, today, now),
        yesterday=inventory.period_totals(session, today - timedelta(days=1), today),
        last_7_days=last_7,
        previous_7_days=previous_7,
        revenue_change_pct=_change_pct(last_7.revenue, previous_7.revenue),
        low_stock_count=len(low_stock),
        stockout_risk_count=sum(i.stockout_risk for i in low_stock),
        product_count=int(product_count),
        inventory_value_at_cost=round((stock_value_cents or 0) / 100, 2),
    )

    # Fill in days without sales so the chart has one point per day.
    by_day = {
        b.key: b
        for b in inventory.sales_summary(session, days=trend_days - 1, group_by="day", now=now).breakdown
    }
    trend = []
    for offset in range(trend_days - 1, -1, -1):
        day = (today - timedelta(days=offset)).date()
        bucket = by_day.get(day.isoformat())
        trend.append(
            TrendPoint(
                date=day,
                revenue=bucket.revenue if bucket else 0.0,
                transactions=bucket.transactions if bucket else 0,
                partial=offset == 0,
            )
        )

    return Overview(
        generated_at=now,
        currency=currency,
        kpis=kpis,
        revenue_trend=trend,
        top_products=inventory.top_products(session, days=7, limit=5, now=now),
        urgent_stock=low_stock[:5],
    )
