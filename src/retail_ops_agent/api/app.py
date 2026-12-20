"""HTTP API for the web console: store overview, chat with the agent, and direct MCP tool calls.

The API holds one in-process MCP client for its whole lifetime. Chat sessions live in memory and are
lost on restart, which is fine for a single-store console.
"""

import argparse
import asyncio
import json
import logging
import time
import uuid
from collections import OrderedDict
from collections.abc import AsyncIterator
from contextlib import asynccontextmanager
from dataclasses import asdict, dataclass, field
from pathlib import Path
from typing import Any

import openai
from fastapi import FastAPI, HTTPException, Request
from fastapi.responses import JSONResponse, StreamingResponse
from fastapi.staticfiles import StaticFiles
from mcp import Client
from mcp_types import TextContent
from pydantic import BaseModel, Field
from sqlalchemy.orm import Session, sessionmaker

from retail_ops_agent import __version__
from retail_ops_agent.agent.chat import Answered, PosAgent, ToolFinished, ToolStarted, Turn, Usage
from retail_ops_agent.config import PROJECT_ROOT, Settings, get_settings
from retail_ops_agent.db import get_session_factory, init_db
from retail_ops_agent.invoices.extract import InvoiceExtractor
from retail_ops_agent.invoices.service import DEFAULT_STORAGE
from retail_ops_agent.mcp_server.server import create_server
from retail_ops_agent.services import analytics
from retail_ops_agent.services.analytics import Overview

from .invoices import build_router as invoice_router

MAX_SESSIONS = 50
FRONTEND_DIST = PROJECT_ROOT / "frontend" / "dist"

log = logging.getLogger("retail_ops_agent.api")


# ---------- Schemas ----------


class ToolCallRequest(BaseModel):
    arguments: dict[str, Any] = Field(default_factory=dict)


class ToolCallResponse(BaseModel):
    is_error: bool
    structured_content: Any = None
    text: str
    duration_ms: int


class ChatRequest(BaseModel):
    message: str = Field(min_length=1, max_length=4000)
    session_id: str | None = None


class ToolStepOut(BaseModel):
    name: str
    arguments: dict[str, Any] | str
    output: str
    is_error: bool
    duration_ms: int


class UsageOut(BaseModel):
    input_tokens: int
    output_tokens: int
    tool_calls: int
    cost_usd: float | None = None


class TurnOut(BaseModel):
    question: str
    answer: str
    steps: list[ToolStepOut]
    usage: UsageOut
    duration_ms: int


class ChatResponse(BaseModel):
    session_id: str
    answer: str
    steps: list[ToolStepOut]
    usage: UsageOut
    session_usage: UsageOut
    duration_ms: int


class SessionOut(BaseModel):
    session_id: str
    turns: list[TurnOut]
    session_usage: UsageOut


@dataclass
class ChatSession:
    agent: PosAgent
    lock: asyncio.Lock = field(default_factory=asyncio.Lock)


def create_app(
    session_factory: sessionmaker[Session] | None = None,
    settings: Settings | None = None,
    openai_client: Any = None,
    invoice_extractor: InvoiceExtractor | None = None,
    invoice_storage: Path = DEFAULT_STORAGE,
) -> FastAPI:
    settings = settings or get_settings()
    started_at = time.time()

    @asynccontextmanager
    async def lifespan(app: FastAPI):
        factory = session_factory or get_session_factory()
        init_db(factory)
        async with Client(create_server(factory)) as mcp:
            app.state.db = factory
            app.state.mcp = mcp
            app.state.tools = (await mcp.list_tools()).tools
            app.state.sessions = OrderedDict()
            yield

    app = FastAPI(title="Retail Ops Agent API", version=__version__, lifespan=lifespan)

    # ---------- Cross-cutting: request IDs, access log, error format ----------

    @app.middleware("http")
    async def request_context(request: Request, call_next):
        request_id = request.headers.get("x-request-id") or uuid.uuid4().hex[:12]
        request.state.request_id = request_id
        started = time.perf_counter()
        response = await call_next(request)
        response.headers["X-Request-ID"] = request_id
        if request.url.path.startswith("/api/"):
            log.info(
                "%s %s -> %s in %d ms [%s]",
                request.method,
                request.url.path,
                response.status_code,
                (time.perf_counter() - started) * 1000,
                request_id,
            )
        return response

    @app.exception_handler(Exception)
    async def unhandled_error(request: Request, exc: Exception) -> JSONResponse:
        request_id = getattr(request.state, "request_id", None)
        log.exception("Unhandled error [%s]", request_id)
        return JSONResponse(
            {"detail": "Internal server error", "request_id": request_id},
            status_code=500,
            headers={"X-Request-ID": request_id or ""},
        )

    # ---------- Helpers ----------

    def mcp_client(request: Request) -> Client:
        return request.app.state.mcp

    def usage_out(usage: Usage) -> UsageOut:
        return UsageOut(
            **asdict(usage), cost_usd=settings.estimate_cost_usd(usage.input_tokens, usage.output_tokens)
        )

    def turn_out(turn: Turn) -> TurnOut:
        return TurnOut(
            question=turn.question,
            answer=turn.answer,
            steps=[ToolStepOut(**asdict(s)) for s in turn.steps],
            usage=usage_out(turn.usage),
            duration_ms=turn.duration_ms,
        )

    def require_openai() -> None:
        if not settings.openai_api_key and openai_client is None:
            raise HTTPException(503, "OPENAI_API_KEY is not set. Add it to .env and restart the API.")

    async def get_or_create_session(request: Request, session_id: str | None) -> tuple[str, ChatSession]:
        sessions: OrderedDict[str, ChatSession] = request.app.state.sessions
        if session_id and session_id in sessions:
            sessions.move_to_end(session_id)
            return session_id, sessions[session_id]
        agent = PosAgent(mcp_client(request), settings, openai_client=openai_client)
        await agent.load_tools()
        new_id = uuid.uuid4().hex
        sessions[new_id] = ChatSession(agent)
        while len(sessions) > MAX_SESSIONS:
            sessions.popitem(last=False)
        return new_id, sessions[new_id]

    # ---------- Status and data ----------

    @app.get("/api/health")
    async def health(request: Request) -> dict[str, Any]:
        return {
            "status": "ok",
            "version": __version__,
            "uptime_s": round(time.time() - started_at),
            "model": settings.openai_model,
            "reasoning_effort": settings.openai_reasoning_effort or None,
            "openai_configured": bool(settings.openai_api_key) or openai_client is not None,
            "cost_tracking": settings.estimate_cost_usd(0, 0) is not None,
            "tools": len(request.app.state.tools),
            "currency": settings.currency,
        }

    @app.get("/api/overview")
    def overview(request: Request) -> Overview:
        # Plain def: FastAPI runs it in a worker thread, so the database queries don't block the loop.
        with request.app.state.db() as session:
            return analytics.overview(session, currency=settings.currency)

    # ---------- MCP tools and prompts ----------

    @app.get("/api/tools")
    async def list_tools(request: Request) -> list[dict[str, Any]]:
        return [
            {
                "name": t.name,
                "description": t.description,
                "input_schema": t.input_schema,
                "read_only": bool(t.annotations and t.annotations.read_only_hint),
            }
            for t in request.app.state.tools
        ]

    @app.post("/api/tools/{name}")
    async def call_tool(name: str, body: ToolCallRequest, request: Request) -> ToolCallResponse:
        if name not in {t.name for t in request.app.state.tools}:
            raise HTTPException(404, f"Unknown tool {name!r}")
        started = time.perf_counter()
        result = await mcp_client(request).call_tool(name, body.arguments)
        return ToolCallResponse(
            is_error=bool(result.is_error),
            structured_content=result.structured_content,
            text="\n".join(b.text for b in result.content if isinstance(b, TextContent)),
            duration_ms=round((time.perf_counter() - started) * 1000),
        )

    @app.get("/api/prompts")
    async def list_prompts(request: Request) -> list[dict[str, Any]]:
        prompts = (await mcp_client(request).list_prompts()).prompts
        return [{"name": p.name, "title": p.title, "description": p.description} for p in prompts]

    @app.get("/api/prompts/{name}")
    async def get_prompt(name: str, request: Request) -> dict[str, str]:
        try:
            prompt = await mcp_client(request).get_prompt(name)
        except Exception as exc:
            raise HTTPException(404, f"Unknown prompt {name!r}") from exc
        content = prompt.messages[0].content
        return {"name": name, "text": content.text if isinstance(content, TextContent) else ""}

    # ---------- Chat ----------

    @app.post("/api/chat")
    async def chat(body: ChatRequest, request: Request) -> ChatResponse:
        require_openai()
        session_id, session = await get_or_create_session(request, body.session_id)
        if session.lock.locked():
            raise HTTPException(409, "This chat is still answering the previous question.")
        async with session.lock:
            try:
                turn = await session.agent.ask(body.message)
            except openai.APIError as exc:
                raise HTTPException(502, f"OpenAI error: {exc}") from exc
        return ChatResponse(
            session_id=session_id,
            answer=turn.answer,
            steps=[ToolStepOut(**asdict(s)) for s in turn.steps],
            usage=usage_out(turn.usage),
            session_usage=usage_out(session.agent.usage),
            duration_ms=turn.duration_ms,
        )

    @app.post("/api/chat/stream")
    async def chat_stream(body: ChatRequest, request: Request) -> StreamingResponse:
        """Server-sent events: session, tool_start, tool_end, then answer (or error)."""
        require_openai()
        session_id, session = await get_or_create_session(request, body.session_id)
        if session.lock.locked():
            raise HTTPException(409, "This chat is still answering the previous question.")

        def sse(event: str, data: Any) -> str:
            payload = data.model_dump_json() if isinstance(data, BaseModel) else json.dumps(data, default=str)
            return f"event: {event}\ndata: {payload}\n\n"

        async def events() -> AsyncIterator[str]:
            async with session.lock:
                yield sse("session", {"session_id": session_id})
                try:
                    async for event in session.agent.stream(body.message):
                        if isinstance(event, ToolStarted):
                            yield sse("tool_start", asdict(event))
                        elif isinstance(event, ToolFinished):
                            yield sse("tool_end", {"index": event.index, "step": asdict(event.step)})
                        elif isinstance(event, Answered):
                            yield sse(
                                "answer",
                                {
                                    "turn": turn_out(event.turn).model_dump(),
                                    "session_usage": usage_out(session.agent.usage).model_dump(),
                                },
                            )
                except openai.APIError as exc:
                    yield sse("error", {"detail": f"OpenAI error: {exc}"})
                except Exception:
                    log.exception("Chat stream failed [%s]", request.state.request_id)
                    yield sse("error", {"detail": "Internal error while answering. See the API log."})

        return StreamingResponse(
            events(),
            media_type="text/event-stream",
            headers={"Cache-Control": "no-cache", "X-Accel-Buffering": "no"},
        )

    @app.get("/api/chat/{session_id}")
    async def get_chat(session_id: str, request: Request) -> SessionOut:
        session: ChatSession | None = request.app.state.sessions.get(session_id)
        if session is None:
            raise HTTPException(404, "Chat session not found. It may have expired or the API restarted.")
        return SessionOut(
            session_id=session_id,
            turns=[turn_out(t) for t in session.agent.transcript],
            session_usage=usage_out(session.agent.usage),
        )

    @app.delete("/api/chat/{session_id}", status_code=204)
    async def reset_chat(session_id: str, request: Request) -> None:
        request.app.state.sessions.pop(session_id, None)

    app.include_router(invoice_router(settings, invoice_extractor, invoice_storage))

    # Serve the built React app (npm run build) from the same origin, if it exists.
    if FRONTEND_DIST.is_dir():
        app.mount("/", StaticFiles(directory=FRONTEND_DIST, html=True), name="frontend")

    return app


def main() -> None:
    import uvicorn

    parser = argparse.ArgumentParser(description="Run the Retail Ops Agent HTTP API.")
    parser.add_argument("--host", default="127.0.0.1")
    parser.add_argument("--port", type=int, default=8000)
    parser.add_argument("--reload", action="store_true", help="auto-reload on code changes")
    args = parser.parse_args()
    logging.basicConfig(level=logging.INFO, format="%(asctime)s %(levelname)s %(name)s: %(message)s")
    uvicorn.run(
        "retail_ops_agent.api.app:create_app",
        factory=True,
        host=args.host,
        port=args.port,
        reload=args.reload,
    )


if __name__ == "__main__":
    main()
