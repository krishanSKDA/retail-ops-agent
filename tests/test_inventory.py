from datetime import timedelta

import pytest

from retail_ops_agent.db.seed import LOW_STOCK_SKUS, PRODUCTS
from retail_ops_agent.services import inventory

from .conftest import NOW


def test_search_products_matches_name_and_sku(session):
    by_name = inventory.search_products(session, "cement")
    assert {p.sku for p in by_name} == {"CEM-001", "SOL-125"}
    by_sku = inventory.search_products(session, "led-09")
    assert [p.sku for p in by_sku] == ["LED-09W"]


def test_search_products_filters_category(session):
    results = inventory.search_products(session, category="paint", limit=100)
    assert results and all(p.category == "Paint" for p in results)


def test_get_product_returns_margin_and_supplier(session):
    product = inventory.get_product(session, "CEM-001")
    assert product is not None
    assert product.price == 9.50 and product.cost == 7.20
    assert product.margin_pct == pytest.approx(24.2, abs=0.1)
    assert product.supplier == "BuildRight Distributors"


def test_get_product_unknown_sku(session):
    assert inventory.get_product(session, "NOPE-999") is None


def test_list_categories(session):
    assert inventory.list_categories(session) == sorted({p[2] for p in PRODUCTS})


def test_low_stock_items_are_at_or_below_reorder_level_and_sorted(session):
    items = inventory.list_low_stock(session, limit=100, now=NOW)
    assert {i.sku for i in items} <= LOW_STOCK_SKUS
    assert all(i.stock_qty <= i.reorder_level for i in items)
    days = [i.days_of_stock_left for i in items if i.days_of_stock_left is not None]
    assert days == sorted(days)
    for i in items:
        if i.days_of_stock_left is not None:
            assert i.stockout_risk == (i.days_of_stock_left <= i.supplier_lead_time_days)


def test_sales_summary_breakdown_adds_up(session):
    summary = inventory.sales_summary(session, days=7, group_by="day", now=NOW)
    # 7 full past days, plus today once the first sale has happened
    assert len(summary.breakdown) in (7, 8)
    assert summary.period_start == (NOW - timedelta(days=7)).replace(hour=0, minute=0, second=0)
    assert summary.revenue == pytest.approx(sum(b.revenue for b in summary.breakdown), abs=0.01)
    assert summary.units_sold == sum(b.units_sold for b in summary.breakdown)
    assert summary.transactions == sum(b.transactions for b in summary.breakdown)
    assert 0 < summary.gross_profit < summary.revenue
    assert summary.avg_basket_value == pytest.approx(summary.revenue / summary.transactions, abs=0.01)


def test_sales_summary_by_category_sorted_by_revenue(session):
    summary = inventory.sales_summary(session, days=30, group_by="category", now=NOW)
    revenues = [b.revenue for b in summary.breakdown]
    assert revenues == sorted(revenues, reverse=True)


def test_top_products_ranking(session):
    by_revenue = inventory.top_products(session, days=30, limit=5, rank_by="revenue", now=NOW)
    assert len(by_revenue) == 5
    assert [p.revenue for p in by_revenue] == sorted((p.revenue for p in by_revenue), reverse=True)
    by_units = inventory.top_products(session, days=30, limit=5, rank_by="units", now=NOW)
    assert [p.units_sold for p in by_units] == sorted((p.units_sold for p in by_units), reverse=True)


def test_list_suppliers_counts_products(session):
    suppliers = inventory.list_suppliers(session)
    assert len(suppliers) == 5
    assert sum(s.product_count for s in suppliers) == len(PRODUCTS)
