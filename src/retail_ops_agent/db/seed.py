"""Deterministic demo data: a small hardware store with ~90 days of sales history.

Sales dates are generated relative to "now" so queries like "last 7 days" always return data.
"""

import argparse
import random
from datetime import date, datetime, timedelta

from sqlalchemy import func, select
from sqlalchemy.orm import Session

from .models import Base, Product, Sale, SaleItem, Supplier

SUPPLIERS = [
    ("BuildRight Distributors", "orders@buildright.example", "+1-555-0101", 3),
    ("ToolMaster Wholesale", "sales@toolmaster.example", "+1-555-0102", 5),
    ("ColorCoat Paints", "trade@colorcoat.example", "+1-555-0103", 4),
    ("FlowLine Plumbing Supply", "orders@flowline.example", "+1-555-0104", 7),
    ("Volt Electrical Co.", "b2b@voltelectric.example", "+1-555-0105", 6),
]

# (sku, name, category, unit, cost, price, supplier_index, popularity)
PRODUCTS = [
    ("CEM-001", "Portland Cement 50kg", "Building Materials", "bag", 7.20, 9.50, 0, 9),
    ("SND-001", "River Sand 25kg", "Building Materials", "bag", 2.10, 3.40, 0, 6),
    ("BRK-001", "Red Clay Brick", "Building Materials", "pcs", 0.32, 0.55, 0, 8),
    ("RBR-010", "Steel Rebar 10mm x 6m", "Building Materials", "pcs", 6.80, 9.20, 0, 4),
    ("PLY-012", "Plywood Sheet 12mm", "Building Materials", "sheet", 18.50, 26.00, 0, 3),
    ("HAM-016", "Claw Hammer 16oz", "Hand Tools", "pcs", 6.50, 11.99, 1, 3),
    ("SCR-SET", "Screwdriver Set 6pc", "Hand Tools", "set", 5.40, 9.99, 1, 3),
    ("TAP-005", "Measuring Tape 5m", "Hand Tools", "pcs", 2.30, 4.99, 1, 4),
    ("WRN-ADJ", "Adjustable Wrench 10in", "Hand Tools", "pcs", 4.80, 8.99, 1, 2),
    ("PLR-008", "Combination Pliers 8in", "Hand Tools", "pcs", 3.90, 7.49, 1, 2),
    ("DRL-18V", "Cordless Drill 18V", "Power Tools", "pcs", 48.00, 79.00, 1, 1),
    ("GRD-115", "Angle Grinder 115mm", "Power Tools", "pcs", 31.00, 54.00, 1, 1),
    ("DBT-SET", "Drill Bit Set 13pc", "Power Tools", "set", 6.20, 12.49, 1, 2),
    ("CUT-115", "Cutting Disc 115mm", "Power Tools", "pcs", 0.60, 1.49, 1, 5),
    ("PNT-WHT4", "Emulsion Paint White 4L", "Paint", "can", 11.50, 18.99, 2, 5),
    ("PNT-WHT20", "Emulsion Paint White 20L", "Paint", "can", 42.00, 64.00, 2, 2),
    ("PNT-ENM1", "Gloss Enamel Black 1L", "Paint", "can", 5.10, 8.99, 2, 3),
    ("PRM-004", "Wall Primer 4L", "Paint", "can", 8.90, 14.50, 2, 3),
    ("BRS-050", "Paint Brush 2in", "Paint", "pcs", 0.90, 2.49, 2, 5),
    ("RLR-009", "Paint Roller 9in", "Paint", "pcs", 2.40, 4.99, 2, 4),
    ("PVC-050", "PVC Pipe 50mm x 3m", "Plumbing", "pcs", 4.10, 6.99, 3, 4),
    ("PVC-020", "PVC Pipe 20mm x 3m", "Plumbing", "pcs", 1.60, 2.99, 3, 5),
    ("ELB-020", "PVC Elbow 20mm", "Plumbing", "pcs", 0.18, 0.45, 3, 7),
    ("TAP-BRS", "Brass Bib Tap 1/2in", "Plumbing", "pcs", 3.70, 6.99, 3, 2),
    ("TFL-TAP", "PTFE Thread Seal Tape", "Plumbing", "roll", 0.25, 0.79, 3, 6),
    ("SOL-125", "PVC Solvent Cement 125ml", "Plumbing", "tube", 1.30, 2.69, 3, 4),
    ("CBL-25", "Electrical Cable 2.5mm 100m", "Electrical", "roll", 38.00, 55.00, 4, 2),
    ("CBL-15", "Electrical Cable 1.5mm 100m", "Electrical", "roll", 26.00, 39.00, 4, 2),
    ("SWT-1G", "Light Switch 1-Gang", "Electrical", "pcs", 0.85, 1.99, 4, 5),
    ("SKT-13A", "Power Socket 13A", "Electrical", "pcs", 1.40, 2.99, 4, 5),
    ("LED-09W", "LED Bulb 9W", "Electrical", "pcs", 0.95, 2.49, 4, 8),
    ("MCB-16A", "Circuit Breaker 16A", "Electrical", "pcs", 2.90, 5.49, 4, 2),
    ("INS-TAP", "Insulation Tape", "Electrical", "roll", 0.30, 0.89, 4, 6),
    ("NLS-050", "Wire Nails 50mm 1kg", "Fasteners", "box", 1.70, 3.20, 0, 5),
    ("SCW-040", "Wood Screws 40mm 100pc", "Fasteners", "box", 1.90, 3.99, 1, 4),
    ("ANC-008", "Wall Plugs 8mm 100pc", "Fasteners", "box", 1.10, 2.49, 1, 4),
    ("BLT-M10", "Hex Bolt M10 with Nut", "Fasteners", "pcs", 0.22, 0.59, 1, 5),
    ("GLV-WRK", "Work Gloves", "Safety", "pair", 1.20, 2.99, 1, 3),
    ("GOG-SAF", "Safety Goggles", "Safety", "pcs", 1.60, 3.99, 1, 2),
    ("MSK-N95", "Dust Mask N95", "Safety", "pcs", 0.55, 1.49, 1, 3),
]

# A few items are deliberately understocked so low-stock and reorder features have something to find.
LOW_STOCK_SKUS = {"CEM-001", "LED-09W", "ELB-020", "PNT-WHT4", "CUT-115", "TFL-TAP"}

PAYMENT_METHODS = ["cash", "card", "card", "mobile"]


def _cents(amount: float) -> int:
    return round(amount * 100)


def seed(session: Session, *, days: int = 90, rng_seed: int = 42, now: datetime | None = None) -> None:
    rng = random.Random(rng_seed)
    now = (now or datetime.now()).replace(microsecond=0)

    suppliers = [Supplier(name=n, email=e, phone=p, lead_time_days=lt) for n, e, p, lt in SUPPLIERS]
    session.add_all(suppliers)

    products: list[Product] = []
    weights: list[int] = []
    for sku, name, category, unit, cost, price, supplier_idx, popularity in PRODUCTS:
        reorder_level = max(5, popularity * 4)
        if sku in LOW_STOCK_SKUS:
            stock = rng.randint(0, reorder_level)
        else:
            stock = rng.randint(reorder_level + 5, reorder_level * 6)
        products.append(
            Product(
                sku=sku,
                name=name,
                category=category,
                unit=unit,
                cost_cents=_cents(cost),
                price_cents=_cents(price),
                stock_qty=stock,
                reorder_level=reorder_level,
                supplier=suppliers[supplier_idx],
            )
        )
        weights.append(popularity)
    session.add_all(products)

    for day_offset in range(days, -1, -1):
        day = (now - timedelta(days=day_offset)).date()
        _add_day_sales(session, products, weights, day, _trend_bonus(day_offset), after=None, until=now)

    session.commit()


def _trend_bonus(days_ago: int) -> int:
    """Sales trend up slightly: one extra sale per day for every 15 days closer to today."""
    return max(0, 6 - days_ago // 15)


def _add_day_sales(
    session: Session,
    products: list[Product],
    weights: list[int],
    day: date,
    trend_bonus: int,
    after: datetime | None,
    until: datetime,
) -> int:
    """Generate one day's sales, keeping only those in (after, until].

    Each day uses its own random generator keyed by the date, so a day always produces the same sales
    and a later top-up of a partly-filled day adds only the missing ones.
    """
    rng = random.Random(f"sales-{day.isoformat()}")
    base = 18 + (8 if day.weekday() >= 5 else 0) + trend_bonus  # weekends are busier
    added = 0
    for _ in range(rng.randint(base - 5, base + 5)):
        sold_at = datetime(
            day.year, day.month, day.day, rng.randint(8, 18), rng.randint(0, 59), rng.randint(0, 59)
        )
        payment = rng.choice(PAYMENT_METHODS)
        picked = set(rng.choices(range(len(products)), weights=weights, k=rng.randint(1, 4)))
        lines = []
        for idx in sorted(picked):
            product = products[idx]
            qty = rng.randint(1, 10) if product.unit in {"bag", "pcs", "roll"} else rng.randint(1, 3)
            lines.append((product, qty))
        if sold_at > until or (after is not None and sold_at <= after):
            continue
        sale = Sale(sold_at=sold_at, payment_method=payment)
        for product, qty in lines:
            sale.items.append(SaleItem(product=product, quantity=qty, unit_price_cents=product.price_cents))
        session.add(sale)
        added += 1
    return added


def top_up_demo_sales(session: Session, now: datetime | None = None) -> int:
    """Add demo sales from the last recorded sale up to now, so the demo store never looks stale."""
    now = (now or datetime.now()).replace(microsecond=0)
    last_sale = session.scalar(select(func.max(Sale.sold_at)))
    if last_sale is None or last_sale >= now:
        return 0
    products = list(session.scalars(select(Product).order_by(Product.id)))
    popularity = {p[0]: p[7] for p in PRODUCTS}
    weights = [popularity.get(p.sku, 1) for p in products]
    added = 0
    day = last_sale.date()
    while day <= now.date():
        added += _add_day_sales(session, products, weights, day, _trend_bonus(0), after=last_sale, until=now)
        day += timedelta(days=1)
    session.commit()
    return added


def seed_if_empty(session: Session) -> bool:
    if session.scalar(select(func.count()).select_from(Product)):
        return False
    seed(session)
    return True


def main() -> None:
    from .session import get_session_factory

    parser = argparse.ArgumentParser(description="Load demo POS data into the configured database.")
    parser.add_argument("--reset", action="store_true", help="drop all tables and re-seed")
    args = parser.parse_args()

    factory = get_session_factory()
    engine = factory.kw["bind"]
    if args.reset:
        Base.metadata.drop_all(engine)
    Base.metadata.create_all(engine)
    with factory() as session:
        print("Seeded demo data." if seed_if_empty(session) else "Database already has data; use --reset.")


if __name__ == "__main__":
    main()
