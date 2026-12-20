from datetime import timedelta

import pytest

from retail_ops_agent.db.seed import PRODUCTS
from retail_ops_agent.services import analytics, inventory

from .conftest import NOW


@pytest.fixture
def ov(session):
    return analytics.overview(session, now=NOW)


def test_trend_has_one_point_per_day_ending_today(ov):
    assert len(ov.revenue_trend) == 30
    assert ov.revenue_trend[-1].date == NOW.date() and ov.revenue_trend[-1].partial
    assert not any(p.partial for p in ov.revenue_trend[:-1])
    dates = [p.date for p in ov.revenue_trend]
    assert all(b - a == timedelta(days=1) for a, b in zip(dates, dates[1:], strict=False))


def test_kpis_match_service_queries(session, ov):
    today = NOW.replace(hour=0, minute=0, second=0, microsecond=0)
    expected_7 = inventory.period_totals(session, today - timedelta(days=7), today)
    assert ov.kpis.last_7_days == expected_7
    assert ov.kpis.yesterday.revenue == ov.revenue_trend[-2].revenue
    assert ov.kpis.today.revenue == ov.revenue_trend[-1].revenue
    prev = ov.kpis.previous_7_days.revenue
    assert ov.kpis.revenue_change_pct == pytest.approx((expected_7.revenue - prev) / prev * 100, abs=0.1)


def test_stock_kpis(session, ov):
    low = inventory.list_low_stock(session, limit=100, now=NOW)
    assert ov.kpis.low_stock_count == len(low)
    assert ov.kpis.stockout_risk_count == sum(i.stockout_risk for i in low)
    assert ov.kpis.product_count == len(PRODUCTS)
    assert ov.kpis.inventory_value_at_cost > 0
    assert len(ov.urgent_stock) <= 5 and len(ov.top_products) == 5


def test_top_up_fills_missing_days_without_duplicates(tmp_path):
    from sqlalchemy import func, select
    from sqlalchemy.orm import sessionmaker

    from retail_ops_agent.db.models import Base, Sale
    from retail_ops_agent.db.seed import seed, top_up_demo_sales
    from retail_ops_agent.db.session import make_engine

    engine = make_engine(f"sqlite:///{(tmp_path / 'topup.db').as_posix()}")
    Base.metadata.create_all(engine)
    factory = sessionmaker(engine)
    seeded_at = NOW.replace(hour=12, minute=0, second=0) - timedelta(days=5)

    with factory() as s:
        seed(s, days=10, now=seeded_at)
        before = s.scalar(select(func.count(Sale.id)))
        added = top_up_demo_sales(s, now=NOW)
        assert added > 0
        assert s.scalar(select(func.count(Sale.id))) == before + added
        days_with_sales = {d for (d,) in s.execute(select(func.date(Sale.sold_at)).distinct())}
        for offset in range(1, 5):  # every full day since seeding now has sales
            assert (NOW - timedelta(days=offset)).date().isoformat() in days_with_sales
        assert top_up_demo_sales(s, now=NOW) == 0  # idempotent


def test_top_up_matches_a_fresh_seed(tmp_path):
    """Topping up a stale database gives the same sales as seeding fresh, thanks to per-day generators."""
    from sqlalchemy import select
    from sqlalchemy.orm import sessionmaker

    from retail_ops_agent.db.models import Base, Sale
    from retail_ops_agent.db.seed import seed, top_up_demo_sales
    from retail_ops_agent.db.session import make_engine

    def sale_times(name, seeded_at):
        engine = make_engine(f"sqlite:///{(tmp_path / name).as_posix()}")
        Base.metadata.create_all(engine)
        with sessionmaker(engine)() as s:
            seed(s, days=3, now=seeded_at)
            top_up_demo_sales(s, now=NOW)
            cutoff = (NOW - timedelta(days=1)).replace(hour=0, minute=0, second=0, microsecond=0)
            return sorted(t for (t,) in s.execute(select(Sale.sold_at).where(Sale.sold_at >= cutoff)))

    assert sale_times("stale.db", NOW - timedelta(days=2)) == sale_times("fresh.db", NOW)


def test_avg_basket_value_is_serialized(ov):
    assert "avg_basket_value" in ov.model_dump()["kpis"]["last_7_days"]
