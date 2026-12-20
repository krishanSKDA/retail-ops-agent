"""Tests the agent's tool-calling loop against the real MCP server, with a scripted fake OpenAI client."""

import json
from types import SimpleNamespace

import pytest
from mcp import Client

from retail_ops_agent.agent.chat import Answered, PosAgent, ToolFinished, ToolStarted
from retail_ops_agent.config import Settings
from retail_ops_agent.mcp_server.server import create_server

pytestmark = pytest.mark.anyio


def function_call(name: str, args: dict, call_id: str) -> SimpleNamespace:
    return SimpleNamespace(type="function_call", name=name, arguments=json.dumps(args), call_id=call_id)


def response(output: list, text: str = "") -> SimpleNamespace:
    return SimpleNamespace(
        output=output, output_text=text, usage=SimpleNamespace(input_tokens=100, output_tokens=20)
    )


class FakeResponses:
    def __init__(self, scripted: list):
        self.scripted = scripted
        self.requests: list[dict] = []

    async def create(self, **kwargs):
        self.requests.append({**kwargs, "input": list(kwargs["input"])})
        return self.scripted.pop(0)


@pytest.fixture
async def mcp_client(session_factory):
    async with Client(create_server(session_factory)) as c:
        yield c


async def test_agent_calls_tool_and_feeds_result_back(mcp_client):
    fake = FakeResponses(
        [
            response([function_call("get_product", {"sku": "CEM-001"}, "call_1")]),
            response([SimpleNamespace(type="message")], text="Cement sells for 9.50."),
        ]
    )
    settings = Settings(openai_api_key="test", openai_model="gpt-5.4-nano")
    agent = PosAgent(mcp_client, settings, openai_client=SimpleNamespace(responses=fake))
    await agent.load_tools()

    turn = await agent.ask("How much is cement?")

    assert turn.answer == "Cement sells for 9.50."
    assert turn.tools_used == ["get_product"]
    assert {t["name"] for t in fake.requests[0]["tools"]} >= {"get_product", "list_low_stock"}
    assert fake.requests[0]["reasoning"] == {"effort": "low"}
    tool_output = fake.requests[1]["input"][-1]
    assert tool_output["call_id"] == "call_1"
    assert json.loads(tool_output["output"])["sku"] == "CEM-001"
    assert agent.usage.input_tokens == 200 and agent.usage.tool_calls == 1


async def test_agent_reports_tool_errors_to_model(mcp_client):
    fake = FakeResponses(
        [
            response([function_call("get_product", {"sku": "BAD"}, "call_1")]),
            response([SimpleNamespace(type="message")], text="Not found."),
        ]
    )
    settings = Settings(openai_api_key="test", openai_reasoning_effort="")
    agent = PosAgent(mcp_client, settings, openai_client=SimpleNamespace(responses=fake))
    await agent.load_tools()

    await agent.ask("Price of BAD?")

    assert "reasoning" not in fake.requests[0]
    assert fake.requests[1]["input"][-1]["output"].startswith("ERROR:")


async def test_agent_rolls_back_history_when_openai_fails(mcp_client):
    class Boom:
        async def create(self, **kwargs):
            raise RuntimeError("network down")

    agent = PosAgent(
        mcp_client, Settings(openai_api_key="test"), openai_client=SimpleNamespace(responses=Boom())
    )
    with pytest.raises(RuntimeError):
        await agent.ask("hello")
    assert agent.history == []


async def test_stream_yields_tool_events_and_keeps_history(mcp_client):
    fake = FakeResponses(
        [
            response([function_call("get_product", {"sku": "CEM-001"}, "call_1")]),
            response([SimpleNamespace(type="message")], text="9.50"),
        ]
    )
    agent = PosAgent(
        mcp_client, Settings(openai_api_key="test"), openai_client=SimpleNamespace(responses=fake)
    )
    await agent.load_tools()

    events = [e async for e in agent.stream("Price of cement?")]

    assert [type(e) for e in events] == [ToolStarted, ToolFinished, Answered]
    assert events[0].arguments == {"sku": "CEM-001"}
    assert events[1].step.duration_ms >= 0
    assert events[2].turn.question == "Price of cement?" and events[2].turn.duration_ms >= 0
    assert agent.transcript == [events[2].turn]
    # user message, function call, tool output, final message
    assert len(agent.history) == 4


async def test_successful_ask_is_not_rolled_back(mcp_client):
    fake = FakeResponses([response([SimpleNamespace(type="message")], text="hi")])
    agent = PosAgent(
        mcp_client, Settings(openai_api_key="test"), openai_client=SimpleNamespace(responses=fake)
    )
    await agent.ask("hello")
    assert agent.history[0] == {"role": "user", "content": "hello"}
    assert len(agent.transcript) == 1


async def test_agent_stops_after_max_rounds(mcp_client):
    loop = [response([function_call("list_categories", {}, f"c{i}")]) for i in range(3)]
    settings = Settings(openai_api_key="test", agent_max_tool_rounds=3)
    agent = PosAgent(mcp_client, settings, openai_client=SimpleNamespace(responses=FakeResponses(loop)))
    await agent.load_tools()

    turn = await agent.ask("loop forever")

    assert turn.answer.startswith("Stopped")
    assert agent.usage.tool_calls == 3
