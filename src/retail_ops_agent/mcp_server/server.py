"""MCP server exposing read-only POS data to AI clients (Claude Desktop, Cursor, the OpenAI agent, ...).

Every tool here is read-only. Tools that change data (stock updates, purchase orders) will go through
a human-approval step and are added in a later milestone.
"""

import argparse
import logging
import sys
from datetime import date, datetime
from typing import Annotated, Literal

from mcp.server import MCPServer
from mcp.server.mcpserver.exceptions import ToolError
from mcp_types import ToolAnnotations
from pydantic import BaseModel, Field
from sqlalchemy.orm import Session, sessionmaker

from retail_ops_agent.config import get_settings
from retail_ops_agent.db import get_session_factory, init_db
from retail_ops_agent.invoices import service as invoice_service
from retail_ops_agent.services import inventory
from retail_ops_agent.services.inventory import (
    LowStockItem,
    ProductInfo,
    SalesSummary,
    SupplierInfo,
    TopProduct,
)

# stdout carries the MCP protocol when running over stdio, so logs must go to stderr.
logging.basicConfig(
    stream=sys.stderr, level=logging.INFO, format="%(asctime)s %(levelname)s %(name)s: %(message)s"
)
log = logging.getLogger("retail_ops_agent.mcp")

READ_ONLY = ToolAnnotations(
    read_only_hint=True, destructive_hint=False, idempotent_hint=True, open_world_hint=False
)

INSTRUCTIONS = """\
You are connected to the point-of-sale (POS) database of a retail hardware store.
Use these tools to answer questions about products, stock levels, sales and suppliers.
All money values are in the store currency reported by sales_summary. All tools are read-only.
When asked what to reorder, start with list_low_stock and pay attention to stockout_risk.
"""


class InvoiceSummary(BaseModel):
    id: int
    created_at: datetime
    status: str
    file_name: str
    supplier: str | None
    printed_supplier: str
    invoice_number: str
    invoice_date: date | None
    total: float | None
    currency: str | None
    line_count: int
    blocking_count: int
    warning_count: int


Days = Annotated[
    int,
    Field(
        ge=1,
        le=365,
        description="Look-back window: from midnight N days ago until now. "
        "days=1 is yesterday plus today so far; use group_by='day' to separate individual days.",
    ),
]
Limit = Annotated[int, Field(ge=1, le=100, description="Maximum number of rows to return")]


def create_server(session_factory: sessionmaker[Session] | None = None) -> MCPServer:
    factory = session_factory or get_session_factory()
    currency = get_settings().currency
    mcp = MCPServer(name="retail-ops-pos", title="Retail Ops POS", instructions=INSTRUCTIONS, version="0.1.0")

    @mcp.tool(annotations=READ_ONLY)
    def search_products(
        query: Annotated[str, Field(description="Text to match against product name or SKU")] = "",
        category: Annotated[str | None, Field(description="Exact category name to filter by")] = None,
        limit: Limit = 20,
    ) -> list[ProductInfo]:
        """Search the product catalog by name or SKU, optionally within a category."""
        with factory() as session:
            return inventory.search_products(session, query, category, limit)

    @mcp.tool(annotations=READ_ONLY)
    def get_product(sku: Annotated[str, Field(description="Product SKU, e.g. CEM-001")]) -> ProductInfo:
        """Get full details for one product: price, cost, margin, stock and supplier."""
        with factory() as session:
            product = inventory.get_product(session, sku)
        if product is None:
            raise ToolError(f"No product with SKU {sku!r}. Use search_products to find the right SKU.")
        return product

    @mcp.tool(annotations=READ_ONLY)
    def list_categories() -> list[str]:
        """List all product categories in the catalog."""
        with factory() as session:
            return inventory.list_categories(session)

    @mcp.tool(annotations=READ_ONLY)
    def list_low_stock(limit: Limit = 20) -> list[LowStockItem]:
        """List products at or below their reorder level, most urgent first.

        Includes average daily sales over the last 30 days, estimated days of stock left, and
        stockout_risk, which is true when stock will run out before the supplier can deliver.
        """
        with factory() as session:
            return inventory.list_low_stock(session, limit)

    @mcp.tool(annotations=READ_ONLY)
    def sales_summary(
        days: Days = 7,
        group_by: Annotated[
            Literal["day", "category", "payment_method"], Field(description="How to break down the totals")
        ] = "day",
    ) -> SalesSummary:
        """Revenue, gross profit, transactions, units sold and average basket value for a recent period."""
        with factory() as session:
            return inventory.sales_summary(session, days, group_by, currency)

    @mcp.tool(annotations=READ_ONLY)
    def top_products(
        days: Days = 30,
        limit: Limit = 10,
        rank_by: Annotated[Literal["revenue", "units"], Field(description="Ranking metric")] = "revenue",
    ) -> list[TopProduct]:
        """Best-selling products in a recent period, ranked by revenue or units sold."""
        with factory() as session:
            return inventory.top_products(session, days, limit, rank_by)

    @mcp.tool(annotations=READ_ONLY)
    def list_suppliers() -> list[SupplierInfo]:
        """List suppliers with contact details, delivery lead time and number of products supplied."""
        with factory() as session:
            return inventory.list_suppliers(session)

    @mcp.tool(annotations=READ_ONLY)
    def list_invoices(
        status: Annotated[
            Literal["needs_review", "approved", "rejected"] | None,
            Field(description="Only invoices with this status; omit for all"),
        ] = "needs_review",
        limit: Limit = 20,
    ) -> list[InvoiceSummary]:
        """Supplier invoices uploaded for processing, newest first. By default, those waiting for review.

        blocking_count > 0 means something must be fixed before the invoice can be approved.
        """
        with factory() as session:
            return [
                InvoiceSummary(**invoice_service.invoice_summary(i))
                for i in invoice_service.list_invoices(session, status, limit)
            ]

    @mcp.resource("pos://schema", name="POS data model", mime_type="text/markdown")
    def schema() -> str:
        """Describes the POS tables so a client knows what data is available."""
        return SCHEMA_DOC

    @mcp.prompt(title="Daily store briefing")
    def daily_briefing() -> str:
        """A morning briefing: yesterday's sales, weekly trend, and urgent restocking."""
        return (
            "Prepare a short morning briefing for the store manager. "
            "1) Use sales_summary with days=1 and days=7 to compare yesterday against the weekly average. "
            "2) Use top_products for the last 7 days. "
            "3) Use list_low_stock and highlight every item with stockout_risk=true, naming the supplier. "
            "Finish with at most three recommended actions. Keep it under 200 words."
        )

    return mcp


SCHEMA_DOC = """\
# POS data model

- **suppliers**: name, email, phone, lead_time_days
- **products**: sku, name, category, unit, cost, price, stock_qty, reorder_level, supplier
- **sales**: sold_at, payment_method (cash / card / mobile)
- **sale_items**: sale, product, quantity, unit_price

A product is *low stock* when stock_qty <= reorder_level.
"""


def main() -> None:
    parser = argparse.ArgumentParser(description="Run the Retail Ops POS MCP server.")
    parser.add_argument("--transport", choices=["stdio", "streamable-http"], default="stdio")
    parser.add_argument("--host", default="127.0.0.1")
    parser.add_argument("--port", type=int, default=8000)
    args = parser.parse_args()

    factory = get_session_factory()
    init_db(factory)
    server = create_server(factory)
    log.info("Starting MCP server over %s", args.transport)
    if args.transport == "stdio":
        server.run("stdio")
    else:
        server.run("streamable-http", host=args.host, port=args.port)


if __name__ == "__main__":
    main()
