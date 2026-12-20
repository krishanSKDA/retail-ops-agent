# Retail Ops Agent

AI operations agent and **MCP server** for retail point-of-sale (POS) back-office work. It gives AI
assistants safe, structured access to store data (products, stock, sales, suppliers) and will grow
into automated workflows with human approval: invoice extraction, reorder suggestions and reports.

```mermaid
flowchart LR
    subgraph Clients
        A[OpenAI agent<br/>retail-ops-chat]
        B[Claude Desktop / Cursor /<br/>any MCP client]
    end
    A -- MCP over stdio --> S
    B -- MCP over stdio or HTTP --> S
    S[MCP server<br/>retail-ops-mcp] --> L[Service layer<br/>services/inventory.py]
    L --> D[(POS database<br/>SQLite / Postgres)]
```

## Features (milestone 1)

| MCP tool | What it does |
|---|---|
| `search_products` | Find products by name or SKU, optionally within a category |
| `get_product` | Price, cost, margin, stock and supplier for one SKU |
| `list_categories` | All catalog categories |
| `list_low_stock` | Items at or below reorder level, with sales velocity, days of stock left and **stockout risk** vs supplier lead time |
| `sales_summary` | Revenue, gross profit, transactions, basket value; broken down by day, category or payment method |
| `top_products` | Best sellers by revenue or units |
| `list_suppliers` | Supplier contacts, lead times, product counts |

The server also provides a `pos://schema` **resource** and a `daily_briefing` **prompt**.

Design choices:
- **Read-only by design.** Every tool carries `readOnlyHint`. Tools that write data will require human approval (milestone 3).
- **Typed outputs.** Tools return Pydantic models, so clients receive JSON Schema-validated `structuredContent`.
- **Validated inputs.** Argument ranges (for example `days` 1–365) are part of the tool schema and enforced by the server.
- **Business logic is separate from MCP.** `services/` can also back a REST API or scheduled jobs.
- **Agent without a framework.** `agent/chat.py` is a hand-written tool-calling loop on the OpenAI Responses API, with a round limit and token-usage tracking.

## Quick start (Windows PowerShell)

Requires Python 3.12+ and [uv](https://docs.astral.sh/uv/).

```powershell
uv sync                                   # create .venv and install
.\.venv\Scripts\Activate.ps1
Copy-Item .env.example .env               # then put your OPENAI_API_KEY in .env

retail-ops-seed                           # optional: demo data loads automatically on first run anyway
retail-ops-chat                           # interactive chat with your POS data
retail-ops-chat "What should I reorder today?"
```

Example questions:
- *What should I reorder today, and from which suppliers?*
- *Compare this week's revenue with the last 30 days by category.*
- *What are my top 5 products by profit margin among the best sellers?*

### Web console

A React operations console with three pages, light and dark themes, and a layout that works on phones:
- **Overview:** today's revenue, last 7 days vs the 7 before, average sale, products to reorder; a 30-day revenue chart (hover or arrow keys for each day, or switch to a table); reorder items with stockout risk; best sellers. "Get a briefing" and "Plan orders" hand a question to the assistant.
- **Assistant:** answers stream in live. Each tool call appears as it happens and can be expanded to show the arguments and the exact output sent to the model. Shows an elapsed timer, a Stop button, tokens, and optional cost per answer and per session. Copy answers with one click. The conversation survives a page reload.
- **Tools:** run any MCP tool from a form generated from its JSON Schema, or with raw JSON to test validation. Results appear as tables. Needs no API key and costs no tokens.

**Run it with one command** (the API serves the built UI):

```powershell
cd frontend; npm install; npm run build; cd ..    # first time, and after UI changes
retail-ops-api                                    # open http://127.0.0.1:8000
```

**UI development with hot reload** (two terminals):

```powershell
retail-ops-api --reload                           # terminal 1: API on :8000
cd frontend; npm run dev                          # terminal 2: UI on http://localhost:5173 (proxies /api)
```

| Endpoint | Purpose |
|---|---|
| `GET /api/health` | Status, model, version, whether OpenAI and cost tracking are configured |
| `GET /api/overview` | Dashboard figures, 30-day revenue trend, best sellers, urgent stock |
| `GET /api/tools`, `POST /api/tools/{name}` | List MCP tools; call one directly |
| `GET /api/prompts/{name}` | Read an MCP prompt (e.g. `daily_briefing`) |
| `POST /api/chat/stream` | Ask the agent; server-sent events `session`, `tool_start`, `tool_end`, `answer` or `error` |
| `POST /api/chat` | Same, as a single JSON response |
| `GET /api/chat/{id}`, `DELETE /api/chat/{id}` | Restore or end a conversation |

Every response carries an `X-Request-ID` header that matches the API's access log. A chat session answers one
question at a time (a second concurrent request gets `409`). If the browser disconnects mid-answer, the
unfinished exchange is dropped so the conversation stays consistent. Interactive docs: http://127.0.0.1:8000/docs

### Test the MCP server without an API key

```powershell
npx @modelcontextprotocol/inspector .\.venv\Scripts\python.exe -m retail_ops_agent.mcp_server
```

### Use it from Claude Desktop (free plan works)

Add this to `%APPDATA%\Claude\claude_desktop_config.json` and restart Claude Desktop:

```json
{
  "mcpServers": {
    "retail-ops-pos": {
      "command": "D:\\My-Project\\automation-platform\\.venv\\Scripts\\python.exe",
      "args": ["-m", "retail_ops_agent.mcp_server"]
    }
  }
}
```

### Run over HTTP

```powershell
retail-ops-mcp --transport streamable-http --port 8001    # endpoint: http://127.0.0.1:8001/mcp
```

## Configuration

Set in `.env` (see `.env.example`):

| Variable | Default | Notes |
|---|---|---|
| `OPENAI_API_KEY` | — | Needed only by the chat agent |
| `OPENAI_MODEL` | `gpt-5.4-nano` | Cheapest tool-capable model; any Responses API model works |
| `OPENAI_REASONING_EFFORT` | `low` | Set empty for non-reasoning models (e.g. `gpt-4o-mini`) |
| `DATABASE_URL` | `sqlite:///<project>/data/pos.db` | Any SQLAlchemy URL |
| `SEED_DEMO_DATA` | `true` | Loads a demo hardware store into an empty database, and on each start adds demo sales since the last run so the numbers stay current. Set `false` for a real database |
| `OPENAI_INPUT_USD_PER_MTOK`, `OPENAI_OUTPUT_USD_PER_MTOK` | unset | Your model's prices per 1M tokens; when set, the console shows estimated cost |
| `CURRENCY` | `USD` | Reported in sales summaries |

## Development

```powershell
python -m pytest              # 44 tests: services, analytics, MCP protocol, agent loop, HTTP API and streaming
ruff check src tests
ruff format src tests
```

## Project layout

```
src/retail_ops_agent/
  config.py              settings (.env)
  db/                    SQLAlchemy models, session, demo-data seeder
  services/inventory.py  read-only business queries (MCP-independent)
  mcp_server/server.py   MCP tools, resource, prompt; stdio + HTTP transports
  agent/chat.py          OpenAI tool-calling agent that uses the MCP server
  services/analytics.py  dashboard overview (KPIs, trend, urgent stock)
  api/app.py             FastAPI backend: overview, streaming chat, tools, request IDs
frontend/                React + Vite + TypeScript + Tailwind v4 console
  src/pages/             OverviewPage, AssistantPage, ToolsPage
  src/components/        Shell, ui primitives, overview/RevenueChart, assistant/StepList, tools/
  src/lib/               API client (incl. SSE parser), formatting, hooks (routing, theme)
tests/                   pytest suite
```

## Roadmap

- [x] **M1: MCP server** for read-only POS data, plus an OpenAI agent client and a web console for manual testing
- [ ] **M2: Invoice extraction:** PDF or photo of a supplier invoice → structured line items matched to SKUs, with an evaluation dataset that measures accuracy
- [ ] **M3: Reorder agent:** scheduled job drafts purchase orders; a human approves them before anything is sent
- [ ] **M4: Dashboard and observability:** React approval UI, Langfuse traces, per-request cost tracking
- [ ] **M5: Production setup:** Postgres + pgvector, Docker Compose, GitHub Actions CI, cloud deployment
