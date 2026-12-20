"""Terminal chat agent: an OpenAI model that answers questions by calling the POS MCP server's tools.

It launches the MCP server as a subprocess over stdio, turns the MCP tool list into OpenAI function
tools, and runs a tool-calling loop with the Responses API.
"""

import argparse
import asyncio
import contextlib
import json
import sys
import time
from collections.abc import AsyncIterator
from dataclasses import dataclass, field
from typing import Any

from mcp import Client, StdioServerParameters
from mcp_types import CallToolResult, TextContent, Tool
from openai import AsyncOpenAI

from retail_ops_agent.config import PROJECT_ROOT, Settings, get_settings

SYSTEM_PROMPT = """\
You are a retail operations assistant for a hardware store.
Answer using the POS tools; never guess numbers. If a tool returns an error, adjust and retry.
Be concise. Use short tables or bullet points for lists, and always state the period you looked at.
When computing daily averages, use only complete days: leave out today, which is still in progress.
"""


@dataclass
class Usage:
    input_tokens: int = 0
    output_tokens: int = 0
    tool_calls: int = 0

    def add(self, response: Any) -> None:
        if response.usage:
            self.input_tokens += response.usage.input_tokens
            self.output_tokens += response.usage.output_tokens


@dataclass
class ToolStep:
    name: str
    arguments: dict[str, Any] | str
    output: str
    is_error: bool
    duration_ms: int


@dataclass
class Turn:
    answer: str
    question: str = ""
    steps: list[ToolStep] = field(default_factory=list)
    usage: Usage = field(default_factory=Usage)
    duration_ms: int = 0

    @property
    def tools_used(self) -> list[str]:
        return [s.name for s in self.steps]


# Events emitted while the agent works, so a UI can show progress live.
@dataclass
class ToolStarted:
    index: int
    name: str
    arguments: dict[str, Any] | str


@dataclass
class ToolFinished:
    index: int
    step: ToolStep


@dataclass
class Answered:
    turn: Turn


AgentEvent = ToolStarted | ToolFinished | Answered


def mcp_tool_to_openai(tool: Tool) -> dict[str, Any]:
    return {
        "type": "function",
        "name": tool.name,
        "description": tool.description or "",
        "parameters": tool.input_schema,
        "strict": False,
    }


def tool_result_to_text(result: CallToolResult) -> str:
    if result.structured_content is not None and not result.is_error:
        return json.dumps(result.structured_content, default=str)
    text = "\n".join(block.text for block in result.content if isinstance(block, TextContent))
    return f"ERROR: {text}" if result.is_error else text


class PosAgent:
    def __init__(self, mcp_client: Client, settings: Settings, openai_client: AsyncOpenAI | None = None):
        self.mcp = mcp_client
        self.settings = settings
        self.openai = openai_client or AsyncOpenAI(api_key=settings.openai_api_key)
        self.history: list[Any] = []  # OpenAI input items, sent with every request
        self.transcript: list[Turn] = []  # completed question/answer turns, for display
        self.tools: list[dict[str, Any]] = []
        self.usage = Usage()

    async def load_tools(self) -> None:
        listing = await self.mcp.list_tools()
        self.tools = [mcp_tool_to_openai(t) for t in listing.tools]

    async def ask(self, question: str) -> Turn:
        """Answer one question and return the finished turn."""
        turn: Turn | None = None
        async for event in self.stream(question):
            if isinstance(event, Answered):
                turn = event.turn
        assert turn is not None, "stream always ends with an answer"
        return turn

    async def stream(self, question: str) -> AsyncIterator[AgentEvent]:
        """Answer one question, yielding an event for each tool call and finally the answer."""
        checkpoint = len(self.history)
        answered = False
        try:
            async for event in self._run(question):
                if isinstance(event, Answered):
                    self.transcript.append(event.turn)
                    answered = True
                yield event
        except BaseException:
            # Failed or cancelled before answering (e.g. the browser disconnected): drop the
            # half-finished exchange so the next question starts from a valid history.
            if not answered:
                del self.history[checkpoint:]
            raise

    async def _run(self, question: str) -> AsyncIterator[AgentEvent]:
        started_turn = time.perf_counter()
        self.history.append({"role": "user", "content": question})
        turn = Turn(answer="", question=question)
        extra: dict[str, Any] = {}
        if self.settings.openai_reasoning_effort:
            extra["reasoning"] = {"effort": self.settings.openai_reasoning_effort}

        for _ in range(self.settings.agent_max_tool_rounds):
            response = await self.openai.responses.create(
                model=self.settings.openai_model,
                instructions=SYSTEM_PROMPT,
                input=self.history,
                tools=self.tools,
                **extra,
            )
            self.usage.add(response)
            turn.usage.add(response)
            self.history.extend(response.output)

            calls = [item for item in response.output if item.type == "function_call"]
            if not calls:
                turn.answer = response.output_text
                break

            for call in calls:
                self.usage.tool_calls += 1
                turn.usage.tool_calls += 1
                index = len(turn.steps)
                started = time.perf_counter()
                args: dict[str, Any] | str = call.arguments
                with contextlib.suppress(json.JSONDecodeError):
                    args = json.loads(call.arguments or "{}")
                yield ToolStarted(index=index, name=call.name, arguments=args)
                try:
                    if not isinstance(args, dict):
                        raise ValueError("tool arguments were not valid JSON")
                    result = await self.mcp.call_tool(call.name, args)
                    output, is_error = tool_result_to_text(result), bool(result.is_error)
                except Exception as exc:  # report tool failures to the model instead of crashing
                    output, is_error = f"ERROR: {exc}", True
                step = ToolStep(
                    name=call.name,
                    arguments=args,
                    output=output,
                    is_error=is_error,
                    duration_ms=round((time.perf_counter() - started) * 1000),
                )
                turn.steps.append(step)
                yield ToolFinished(index=index, step=step)
                self.history.append(
                    {"type": "function_call_output", "call_id": call.call_id, "output": output}
                )
        else:
            turn.answer = "Stopped: too many tool calls for one question. Try asking something more specific."

        turn.duration_ms = round((time.perf_counter() - started_turn) * 1000)
        yield Answered(turn=turn)


def server_params() -> StdioServerParameters:
    return StdioServerParameters(
        command=sys.executable, args=["-m", "retail_ops_agent.mcp_server"], cwd=str(PROJECT_ROOT)
    )


async def run(question: str | None) -> None:
    settings = get_settings()
    if not settings.openai_api_key:
        sys.exit("OPENAI_API_KEY is not set. Copy .env.example to .env and add your key.")

    async with Client(server_params()) as mcp_client:
        agent = PosAgent(mcp_client, settings)
        await agent.load_tools()
        print(f"Connected to POS MCP server ({len(agent.tools)} tools). Model: {settings.openai_model}")

        questions = [question] if question else None
        while True:
            if questions is not None:
                if not questions:
                    break
                q = questions.pop()
                print(f"\nyou> {q}")
            else:
                try:
                    q = input("\nyou> ").strip()
                except (EOFError, KeyboardInterrupt):
                    break
                if q.lower() in {"exit", "quit"}:
                    break
                if not q:
                    continue

            async for event in agent.stream(q):
                if isinstance(event, ToolStarted):
                    print(f"  -> {event.name}({json.dumps(event.arguments)})", end="", flush=True)
                elif isinstance(event, ToolFinished):
                    status = "error" if event.step.is_error else "ok"
                    print(f"  {status}, {event.step.duration_ms} ms")
                elif isinstance(event, Answered):
                    print(f"\nagent> {event.turn.answer}")

        u = agent.usage
        print(
            f"\nSession usage: {u.input_tokens} input + {u.output_tokens} output tokens, "
            f"{u.tool_calls} tool calls"
        )


def main() -> None:
    parser = argparse.ArgumentParser(description="Chat with your POS data through the MCP server.")
    parser.add_argument("question", nargs="?", help="ask one question and exit (omit for interactive mode)")
    args = parser.parse_args()
    asyncio.run(run(args.question))


if __name__ == "__main__":
    main()
