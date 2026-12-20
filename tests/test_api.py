"""API tests: real MCP server and database, scripted fake OpenAI client."""

import json

import httpx2
import pytest
from fastapi.testclient import TestClient
from openai import APIConnectionError

from retail_ops_agent.api.app import create_app
from retail_ops_agent.config import Settings

from .test_agent import FakeResponses, function_call, response


class FailingResponses:
    async def create(self, **kwargs):
        raise APIConnectionError(request=httpx2.Request("POST", "https://api.openai.com/v1/responses"))


def make_client(session_factory, responses=None, api_key: str | None = "test", **settings_kw) -> TestClient:
    settings = Settings(_env_file=None, openai_api_key=api_key, openai_model="gpt-5.4-nano", **settings_kw)
    fake_openai = type("FakeOpenAI", (), {"responses": responses})() if responses else None
    return TestClient(create_app(session_factory, settings, openai_client=fake_openai))


def message(text: str):
    return response([type("Msg", (), {"type": "message"})()], text=text)


def parse_sse(body: str) -> list[tuple[str, dict]]:
    events = []
    for block in body.strip().split("\n\n"):
        lines = dict(line.split(": ", 1) for line in block.splitlines())
        events.append((lines["event"], json.loads(lines["data"])))
    return events


@pytest.fixture
def client(session_factory):
    with make_client(session_factory) as c:
        yield c


def test_health(client):
    body = client.get("/api/health").json()
    assert body["status"] == "ok" and body["tools"] == 8 and body["model"] == "gpt-5.4-nano"


def test_list_tools_includes_schema(client):
    tools = {t["name"]: t for t in client.get("/api/tools").json()}
    assert tools["sales_summary"]["input_schema"]["properties"]["days"]["maximum"] == 365
    assert all(t["read_only"] for t in tools.values())


def test_call_tool(client):
    body = client.post("/api/tools/get_product", json={"arguments": {"sku": "CEM-001"}}).json()
    assert body["is_error"] is False
    assert body["structured_content"]["sku"] == "CEM-001"


def test_call_tool_error_and_unknown(client):
    assert client.post("/api/tools/get_product", json={"arguments": {"sku": "X"}}).json()["is_error"]
    assert client.post("/api/tools/drop_tables", json={}).status_code == 404


def test_get_prompt(client):
    assert any(p["name"] == "daily_briefing" for p in client.get("/api/prompts").json())
    assert "list_low_stock" in client.get("/api/prompts/daily_briefing").json()["text"]


def test_chat_returns_steps_and_keeps_session(session_factory):
    fake = FakeResponses(
        [
            response([function_call("get_product", {"sku": "CEM-001"}, "c1")]),
            response([type("Msg", (), {"type": "message"})()], text="9.50"),
            response([type("Msg", (), {"type": "message"})()], text="Second answer"),
        ]
    )
    with make_client(session_factory, fake) as c:
        first = c.post("/api/chat", json={"message": "Price of cement?"}).json()
        assert first["answer"] == "9.50"
        assert first["steps"][0]["name"] == "get_product"
        assert first["steps"][0]["arguments"] == {"sku": "CEM-001"}
        assert first["usage"]["tool_calls"] == 1

        second = c.post("/api/chat", json={"message": "And again?", "session_id": first["session_id"]}).json()
        assert second["session_id"] == first["session_id"]
        assert second["session_usage"]["input_tokens"] == 300


def test_chat_without_api_key(session_factory):
    with make_client(session_factory, api_key=None) as c:
        assert c.post("/api/chat", json={"message": "hi"}).status_code == 503


def test_chat_openai_failure_is_502(session_factory):
    with make_client(session_factory, FailingResponses()) as c:
        resp = c.post("/api/chat", json={"message": "hi"})
        assert resp.status_code == 502


def test_responses_carry_request_id(client):
    assert client.get("/api/health").headers["x-request-id"]
    assert client.get("/api/health", headers={"X-Request-ID": "abc123"}).headers["x-request-id"] == "abc123"


def test_overview(client):
    body = client.get("/api/overview").json()
    assert len(body["revenue_trend"]) == 30
    assert body["kpis"]["product_count"] == 40
    assert "avg_basket_value" in body["kpis"]["last_7_days"]


def test_chat_stream_emits_tool_events_then_answer(session_factory):
    fake = FakeResponses(
        [response([function_call("get_product", {"sku": "CEM-001"}, "c1")]), message("Cement is 9.50.")]
    )
    with make_client(session_factory, fake) as c:
        resp = c.post("/api/chat/stream", json={"message": "Price of cement?"})
        assert resp.headers["content-type"].startswith("text/event-stream")
        events = parse_sse(resp.text)

    assert [name for name, _ in events] == ["session", "tool_start", "tool_end", "answer"]
    assert events[1][1] == {"index": 0, "name": "get_product", "arguments": {"sku": "CEM-001"}}
    assert events[2][1]["step"]["is_error"] is False
    answer = events[3][1]
    assert answer["turn"]["answer"] == "Cement is 9.50."
    assert answer["turn"]["question"] == "Price of cement?"
    assert answer["session_usage"]["tool_calls"] == 1


def test_chat_stream_reports_openai_error_as_event(session_factory):
    with make_client(session_factory, FailingResponses()) as c:
        events = parse_sse(c.post("/api/chat/stream", json={"message": "hi"}).text)
    assert [name for name, _ in events] == ["session", "error"]
    assert events[1][1]["detail"].startswith("OpenAI error")


def test_chat_transcript_can_be_restored(session_factory):
    fake = FakeResponses([message("First"), message("Second")])
    with make_client(session_factory, fake) as c:
        sid = c.post("/api/chat", json={"message": "one"}).json()["session_id"]
        c.post("/api/chat", json={"message": "two", "session_id": sid})
        body = c.get(f"/api/chat/{sid}").json()
        assert [(t["question"], t["answer"]) for t in body["turns"]] == [("one", "First"), ("two", "Second")]
        assert c.get("/api/chat/does-not-exist").status_code == 404
        assert c.delete(f"/api/chat/{sid}").status_code == 204
        assert c.get(f"/api/chat/{sid}").status_code == 404


def test_busy_session_is_rejected(session_factory):
    fake = FakeResponses([message("First")])
    with make_client(session_factory, fake) as c:
        sid = c.post("/api/chat", json={"message": "one"}).json()["session_id"]
        c.app.state.sessions[sid].lock = type("BusyLock", (), {"locked": lambda self: True})()
        assert c.post("/api/chat", json={"message": "two", "session_id": sid}).status_code == 409
        assert c.post("/api/chat/stream", json={"message": "two", "session_id": sid}).status_code == 409


def test_cost_estimate_when_prices_configured(session_factory):
    fake = FakeResponses([message("ok")])
    prices = {"openai_input_usd_per_mtok": 0.2, "openai_output_usd_per_mtok": 1.0}
    with make_client(session_factory, fake, **prices) as c:
        assert c.get("/api/health").json()["cost_tracking"] is True
        usage = c.post("/api/chat", json={"message": "hi"}).json()["usage"]
    # fake response: 100 input + 20 output tokens
    assert usage["cost_usd"] == pytest.approx((100 * 0.2 + 20 * 1.0) / 1_000_000)


class FakeExtractor:
    def __init__(self, invoice):
        self.invoice = invoice
        self.calls = 0

    async def extract(self, content, media_type, filename):
        from retail_ops_agent.invoices.extract import ExtractionResult

        self.calls += 1
        return ExtractionResult(self.invoice, "fake-model", 900, 120, 25)


def test_invoice_upload_review_and_approve(fresh_factory, tmp_path):
    from retail_ops_agent.invoices.schema import ExtractedInvoice, ExtractedLine

    extracted = ExtractedInvoice(
        supplier_name="BuildRight Distributors Ltd",
        invoice_number="INV-2026-1",
        invoice_date="2026-12-10",
        currency="USD",
        lines=[
            ExtractedLine(
                description="Portland Cement 50kg",
                supplier_code="CEM-001",
                quantity=10,
                unit_price=7.2,
                line_total=72.0,
            ),
            ExtractedLine(
                description="Mystery item", supplier_code=None, quantity=2, unit_price=1.0, line_total=2.0
            ),
        ],
        subtotal=74.0,
        tax=0.0,
        total=74.0,
    )
    fake = FakeExtractor(extracted)
    settings = Settings(_env_file=None, openai_api_key=None)
    app = create_app(fresh_factory, settings, invoice_extractor=fake, invoice_storage=tmp_path)
    with TestClient(app) as c:
        resp = c.post("/api/invoices", files={"file": ("inv.pdf", b"%PDF-1.4 fake", "application/pdf")})
        assert resp.status_code == 201, resp.text
        inv = resp.json()
        assert inv["status"] == "needs_review" and inv["blocking_count"] == 1
        assert inv["lines"][0]["product"]["sku"] == "CEM-001"

        assert c.get(f"/api/invoices/{inv['id']}/file").content == b"%PDF-1.4 fake"
        listing = c.get("/api/invoices").json()
        assert listing["counts"] == {"needs_review": 1} and listing["invoices"][0]["id"] == inv["id"]

        # approving with an unmatched line is refused
        assert c.post(f"/api/invoices/{inv['id']}/approve", json={}).status_code == 409
        mystery = inv["lines"][1]["id"]
        inv = c.patch(f"/api/invoices/{inv['id']}/lines/{mystery}", json={"ignored": True}).json()
        assert inv["blocking_count"] == 0

        stock_before = inv["lines"][0]["product"]["stock_qty"]
        approved = c.post(f"/api/invoices/{inv['id']}/approve", json={"note": "ok"}).json()
        assert approved["status"] == "approved"
        assert approved["lines"][0]["product"]["stock_qty"] == stock_before + 10

        assert c.get("/api/products", params={"q": "cement"}).json()[0]["sku"] in {"CEM-001", "SOL-125"}
        assert c.get("/api/invoices/9999").status_code == 404


def test_invoice_upload_rejects_bad_files_and_missing_key(fresh_factory, tmp_path):
    settings = Settings(_env_file=None, openai_api_key=None)
    with TestClient(create_app(fresh_factory, settings, invoice_storage=tmp_path)) as c:
        assert c.post("/api/invoices", files={"file": ("a.txt", b"hello", "text/plain")}).status_code == 400
        assert (
            c.post("/api/invoices", files={"file": ("a.pdf", b"%PDF", "application/pdf")}).status_code == 503
        )


def test_cost_is_null_without_prices(session_factory):
    with make_client(session_factory, FakeResponses([message("ok")])) as c:
        assert c.post("/api/chat", json={"message": "hi"}).json()["usage"]["cost_usd"] is None
