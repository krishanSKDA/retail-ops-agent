import pytest
from mcp import Client

from retail_ops_agent.mcp_server.server import create_server

EXPECTED_TOOLS = {
    "search_products",
    "get_product",
    "list_categories",
    "list_low_stock",
    "sales_summary",
    "top_products",
    "list_suppliers",
    "list_invoices",
}

pytestmark = pytest.mark.anyio


@pytest.fixture
async def client(session_factory):
    async with Client(create_server(session_factory)) as c:
        yield c


async def test_lists_all_tools_as_read_only(client):
    tools = (await client.list_tools()).tools
    assert {t.name for t in tools} == EXPECTED_TOOLS
    for tool in tools:
        assert tool.annotations and tool.annotations.read_only_hint, tool.name
        assert tool.description, tool.name


async def test_get_product_returns_structured_content(client):
    result = await client.call_tool("get_product", {"sku": "CEM-001"})
    assert not result.is_error
    assert result.structured_content["name"] == "Portland Cement 50kg"


async def test_unknown_sku_is_a_tool_error(client):
    result = await client.call_tool("get_product", {"sku": "NOPE-999"})
    assert result.is_error
    assert "search_products" in result.content[0].text


async def test_out_of_range_arguments_are_rejected(client):
    result = await client.call_tool("sales_summary", {"days": 0})
    assert result.is_error


async def test_sales_summary_tool(client):
    result = await client.call_tool("sales_summary", {"days": 30, "group_by": "category"})
    assert not result.is_error
    assert result.structured_content["breakdown"]


async def test_schema_resource_and_briefing_prompt(client):
    resource = await client.read_resource("pos://schema")
    assert "reorder_level" in resource.contents[0].text
    prompt = await client.get_prompt("daily_briefing")
    assert "list_low_stock" in prompt.messages[0].content.text
