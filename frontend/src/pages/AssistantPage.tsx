import { useCallback, useEffect, useRef, useState } from "react";
import Markdown from "react-markdown";
import remarkGfm from "remark-gfm";
import { ArrowUp, Check, Copy, PackageSearch, Plus, Square, Sunrise, TrendingUp, Truck } from "lucide-react";
import StepList, { type StepState } from "../components/assistant/StepList";
import { Button, ErrorNotice, Spinner } from "../components/ui";
import { ApiError, api } from "../lib/api";
import { integer, seconds, usd } from "../lib/format";
import { storage } from "../lib/hooks";
import type { Health, TurnOut, Usage } from "../types";

const SESSION_KEY = "assistant.session";

// crypto.randomUUID needs a secure context (https or localhost); fall back when opened over a LAN IP.
const newId = () => globalThis.crypto?.randomUUID?.() ?? `${Date.now()}-${Math.random().toString(36).slice(2)}`;
const MAX_LEN = 4000;

interface UiTurn {
  id: string;
  question: string;
  steps: StepState[];
  status: "running" | "done" | "error" | "stopped";
  answer?: string;
  usage?: Usage;
  durationMs?: number;
  error?: string;
  startedAt: number;
}

const SUGGESTIONS = [
  { icon: Truck, text: "What should I reorder today, and from which suppliers?" },
  { icon: TrendingUp, text: "Compare yesterday's revenue with the 7-day daily average." },
  { icon: PackageSearch, text: "Show everything we sell for plumbing, with stock levels." },
  { icon: Sunrise, text: "Which categories brought in the most revenue in the last 30 days?" },
];

function fromServer(t: TurnOut, i: number): UiTurn {
  return {
    id: `restored-${i}`,
    question: t.question,
    steps: t.steps.map((s, index) => ({
      index,
      name: s.name,
      arguments: s.arguments,
      status: s.is_error ? "error" : "done",
      step: s,
    })),
    status: "done",
    answer: t.answer,
    usage: t.usage,
    durationMs: t.duration_ms,
    startedAt: 0,
  };
}

export default function AssistantPage({
  health,
  draft,
  onDraftTaken,
}: {
  health: Health | null;
  draft: string | null;
  onDraftTaken: () => void;
}) {
  const [turns, setTurns] = useState<UiTurn[]>([]);
  const [sessionId, setSessionId] = useState<string | null>(null);
  const [sessionUsage, setSessionUsage] = useState<Usage | null>(null);
  const [input, setInput] = useState("");
  const [busy, setBusy] = useState(false);
  const [restoring, setRestoring] = useState(true);
  const abortRef = useRef<AbortController | null>(null);
  const scrollRef = useRef<HTMLDivElement>(null);
  const stickToBottom = useRef(true);

  const configured = health?.openai_configured ?? true;

  // Restore the previous conversation after a reload.
  useEffect(() => {
    const saved = storage.get(SESSION_KEY);
    if (!saved) {
      setRestoring(false);
      return;
    }
    api
      .getChat(saved)
      .then((s) => {
        setSessionId(s.session_id);
        setSessionUsage(s.session_usage);
        setTurns(s.turns.map(fromServer));
      })
      .catch(() => storage.remove(SESSION_KEY)) // expired or the API restarted
      .finally(() => setRestoring(false));
  }, []);

  // Keep the newest content in view unless the reader has scrolled up.
  useEffect(() => {
    const el = scrollRef.current;
    if (el && stickToBottom.current) el.scrollTop = el.scrollHeight;
  }, [turns]);

  const updateTurn = (id: string, fn: (t: UiTurn) => UiTurn) =>
    setTurns((all) => all.map((t) => (t.id === id ? fn(t) : t)));

  const send = useCallback(
    async (text: string) => {
      const question = text.trim();
      if (!question || busy) return;
      const id = newId();
      stickToBottom.current = true;
      setInput("");
      setBusy(true);
      setTurns((all) => [...all, { id, question, steps: [], status: "running", startedAt: Date.now() }]);

      const controller = new AbortController();
      abortRef.current = controller;
      let finished = false;
      try {
        await api.streamChat(
          question,
          sessionId,
          (e) => {
            switch (e.event) {
              case "session":
                setSessionId(e.data.session_id);
                storage.set(SESSION_KEY, e.data.session_id);
                break;
              case "tool_start":
                updateTurn(id, (t) => ({
                  ...t,
                  steps: [...t.steps, { index: e.data.index, name: e.data.name, arguments: e.data.arguments, status: "running" }],
                }));
                break;
              case "tool_end":
                updateTurn(id, (t) => ({
                  ...t,
                  steps: t.steps.map((s) =>
                    s.index === e.data.index ? { ...s, status: e.data.step.is_error ? "error" : "done", step: e.data.step } : s,
                  ),
                }));
                break;
              case "answer":
                finished = true;
                setSessionUsage(e.data.session_usage);
                updateTurn(id, (t) => ({
                  ...t,
                  status: "done",
                  answer: e.data.turn.answer,
                  usage: e.data.turn.usage,
                  durationMs: e.data.turn.duration_ms,
                }));
                break;
              case "error":
                finished = true;
                updateTurn(id, (t) => ({ ...t, status: "error", error: e.data.detail }));
                break;
            }
          },
          controller.signal,
        );
        if (!finished) {
          updateTurn(id, (t) => ({ ...t, status: "error", error: "The connection closed before the answer arrived." }));
        }
      } catch (err) {
        if ((err as Error).name === "AbortError") {
          updateTurn(id, (t) => ({ ...t, status: "stopped" }));
        } else {
          const message = err instanceof ApiError ? err.message : "The request failed. Try again.";
          updateTurn(id, (t) => ({ ...t, status: "error", error: message }));
        }
      } finally {
        abortRef.current = null;
        setBusy(false);
      }
    },
    [busy, sessionId],
  );

  // Questions handed over from other pages are asked as soon as the assistant is free.
  const lastDraft = useRef<string | null>(null);
  useEffect(() => {
    if (!draft || busy || restoring || !configured || lastDraft.current === draft) return;
    lastDraft.current = draft;
    onDraftTaken();
    send(draft);
  }, [draft, busy, restoring, configured, onDraftTaken, send]);

  const briefing = async () => {
    try {
      const p = await api.prompt("daily_briefing");
      send(p.text);
    } catch (e) {
      setTurns((all) => [
        ...all,
        { id: newId(), question: "Daily briefing", steps: [], status: "error", error: (e as Error).message, startedAt: 0 },
      ]);
    }
  };

  const newConversation = async () => {
    if (sessionId) await api.resetChat(sessionId).catch(() => undefined);
    storage.remove(SESSION_KEY);
    setSessionId(null);
    setSessionUsage(null);
    setTurns([]);
  };

  const empty = turns.length === 0 && !restoring;

  return (
    <div className="flex h-full flex-col">
      <header className="flex flex-wrap items-center justify-between gap-3 border-b border-line bg-bg px-4 py-3 md:px-8">
        <div>
          <h1 className="narrow text-xl font-semibold leading-tight tracking-tight">Assistant</h1>
          <SessionMeter usage={sessionUsage} />
        </div>
        <div className="flex gap-2">
          <Button size="sm" onClick={briefing} disabled={busy || !configured}>
            <Sunrise className="h-3.5 w-3.5" aria-hidden />
            Daily briefing
          </Button>
          <Button size="sm" onClick={newConversation} disabled={busy || turns.length === 0}>
            <Plus className="h-3.5 w-3.5" aria-hidden />
            New conversation
          </Button>
        </div>
      </header>

      <div
        ref={scrollRef}
        onScroll={(e) => {
          const el = e.currentTarget;
          stickToBottom.current = el.scrollHeight - el.scrollTop - el.clientHeight < 120;
        }}
        className="min-h-0 flex-1 overflow-auto"
        aria-live="polite"
        aria-busy={busy}
      >
        <div className="mx-auto max-w-[760px] px-4 py-6 md:px-6">
          {!configured && (
            <ErrorNotice
              title="The assistant is turned off"
              error="Add OPENAI_API_KEY to the .env file and restart the API. The Overview and Tools pages work without it."
            />
          )}
          {restoring && (
            <p className="flex items-center gap-2 text-sm text-muted">
              <Spinner /> Loading your conversation
            </p>
          )}
          {empty && configured && <EmptyState onPick={send} />}
          <div className="space-y-8">
            {turns.map((t) => (
              <TurnView key={t.id} turn={t} onRetry={() => send(t.question)} canRetry={!busy} />
            ))}
          </div>
        </div>
      </div>

      <Composer
        value={input}
        onChange={setInput}
        onSend={() => send(input)}
        onStop={() => abortRef.current?.abort()}
        busy={busy}
        disabled={!configured}
      />
    </div>
  );
}

function SessionMeter({ usage }: { usage: Usage | null }) {
  if (!usage) return <p className="text-[13px] text-muted">Answers come from your live POS data.</p>;
  return (
    <p className="flex flex-wrap gap-x-4 text-[13px] text-muted">
      <span>
        <span className="tabular-nums text-ink">{integer(usage.input_tokens + usage.output_tokens)}</span> tokens
      </span>
      <span>
        <span className="tabular-nums text-ink">{usage.tool_calls}</span> tool calls
      </span>
      {usage.cost_usd !== null && (
        <span>
          <span className="tabular-nums text-ink">{usd(usage.cost_usd)}</span> estimated cost
        </span>
      )}
    </p>
  );
}

function EmptyState({ onPick }: { onPick: (q: string) => void }) {
  return (
    <div className="pt-6 md:pt-12">
      <h2 className="narrow text-[26px] font-semibold leading-tight tracking-tight">Ask about your store</h2>
      <p className="mt-2 max-w-lg text-sm text-muted">
        The assistant looks up stock, sales and suppliers with the same tools you can run on the Tools page, and shows
        each lookup as it works.
      </p>
      <ul className="mt-6 divide-y divide-line overflow-hidden rounded-[10px] border border-line bg-panel">
        {SUGGESTIONS.map(({ icon: Icon, text }) => (
          <li key={text}>
            <button
              type="button"
              onClick={() => onPick(text)}
              className="flex w-full items-center gap-3 px-4 py-3 text-left text-sm transition-colors hover:bg-well"
            >
              <Icon className="h-4 w-4 shrink-0 text-link" aria-hidden />
              {text}
            </button>
          </li>
        ))}
      </ul>
    </div>
  );
}

function TurnView({ turn, onRetry, canRetry }: { turn: UiTurn; onRetry: () => void; canRetry: boolean }) {
  return (
    <article className="space-y-3">
      <div className="flex justify-end">
        <p
          className="line-clamp-6 max-w-[85%] whitespace-pre-wrap rounded-[14px] rounded-br-sm bg-accent px-3.5 py-2 text-sm text-white"
          title={turn.question.length > 300 ? turn.question : undefined}
        >
          {turn.question}
        </p>
      </div>

      <StepList steps={turn.steps} />

      {turn.status === "running" && <Working startedAt={turn.startedAt} hasSteps={turn.steps.length > 0} />}

      {turn.status === "done" && turn.answer !== undefined && <Answer turn={turn} />}

      {turn.status === "stopped" && <p className="text-sm text-muted">Stopped. Nothing from this question was kept.</p>}

      {turn.status === "error" && (
        <ErrorNotice title="No answer" error={turn.error ?? "Unknown error"} onRetry={canRetry ? onRetry : undefined} />
      )}
    </article>
  );
}

function Working({ startedAt, hasSteps }: { startedAt: number; hasSteps: boolean }) {
  const [now, setNow] = useState(Date.now());
  useEffect(() => {
    const t = setInterval(() => setNow(Date.now()), 100);
    return () => clearInterval(t);
  }, []);
  return (
    <p className="flex items-center gap-2 pl-2 text-[13px] text-muted">
      <Spinner className="h-3.5 w-3.5" />
      {hasSteps ? "Writing the answer" : "Thinking"}
      <span className="tabular-nums text-faint">{((now - startedAt) / 1000).toFixed(1)} s</span>
    </p>
  );
}

function Answer({ turn }: { turn: UiTurn }) {
  const [copied, setCopied] = useState(false);
  const copy = async () => {
    try {
      await navigator.clipboard.writeText(turn.answer ?? "");
      setCopied(true);
      setTimeout(() => setCopied(false), 1500);
    } catch {
      // clipboard blocked; nothing to do
    }
  };
  return (
    <div>
      <div className="prose prose-sm max-w-none text-[15px] leading-relaxed prose-headings:font-semibold prose-h3:text-base prose-table:my-3 prose-th:px-2.5 prose-th:py-1.5 prose-td:px-2.5 prose-td:py-1.5">
        <Markdown
          remarkPlugins={[remarkGfm]}
          components={{
            table: ({ children }) => (
              <div className="overflow-x-auto">
                <table>{children}</table>
              </div>
            ),
            a: ({ children, href }) => (
              <a href={href} target="_blank" rel="noreferrer">
                {children}
              </a>
            ),
          }}
        >
          {turn.answer}
        </Markdown>
      </div>
      <div className="mt-2 flex flex-wrap items-center gap-x-4 gap-y-1 text-xs text-faint">
        <button
          type="button"
          onClick={copy}
          className="inline-flex items-center gap-1 rounded px-1 py-0.5 text-muted hover:bg-well hover:text-ink"
        >
          {copied ? <Check className="h-3.5 w-3.5" aria-hidden /> : <Copy className="h-3.5 w-3.5" aria-hidden />}
          {copied ? "Copied" : "Copy"}
        </button>
        {turn.durationMs !== undefined && <span>Answered in {seconds(turn.durationMs)}</span>}
        {turn.usage && (
          <span className="tabular-nums">
            {integer(turn.usage.input_tokens)} in, {integer(turn.usage.output_tokens)} out tokens
          </span>
        )}
        {turn.usage?.cost_usd != null && <span className="tabular-nums">{usd(turn.usage.cost_usd)}</span>}
      </div>
    </div>
  );
}

function Composer({
  value,
  onChange,
  onSend,
  onStop,
  busy,
  disabled,
}: {
  value: string;
  onChange: (v: string) => void;
  onSend: () => void;
  onStop: () => void;
  busy: boolean;
  disabled: boolean;
}) {
  const ref = useRef<HTMLTextAreaElement>(null);
  useEffect(() => {
    const el = ref.current;
    if (!el) return;
    el.style.height = "auto";
    el.style.height = `${Math.min(el.scrollHeight, 200)}px`;
  }, [value]);

  const tooLong = value.length > MAX_LEN;
  return (
    <div className="border-t border-line bg-bg px-4 py-3 md:px-8">
      <form
        className="mx-auto flex max-w-[760px] items-end gap-2 rounded-[14px] border border-line-strong bg-panel p-2 transition-colors focus-within:border-accent focus-within:ring-3 focus-within:ring-accent-soft"
        onSubmit={(e) => {
          e.preventDefault();
          if (!busy && !tooLong) onSend();
        }}
      >
        <label htmlFor="composer" className="sr-only">
          Your question
        </label>
        <textarea
          id="composer"
          ref={ref}
          value={value}
          onChange={(e) => onChange(e.target.value)}
          onKeyDown={(e) => {
            if (e.key === "Enter" && !e.shiftKey && !e.nativeEvent.isComposing) {
              e.preventDefault();
              if (!busy && !tooLong) onSend();
            }
          }}
          rows={1}
          disabled={disabled}
          placeholder={disabled ? "The assistant needs an OpenAI API key" : "Ask about stock, sales or suppliers"}
          className="max-h-[200px] min-h-9 flex-1 resize-none bg-transparent px-2 py-1.5 text-sm text-ink outline-none placeholder:text-faint disabled:cursor-not-allowed"
        />
        {busy ? (
          <Button variant="secondary" onClick={onStop} aria-label="Stop answering" className="h-9 w-9 px-0">
            <Square className="h-3.5 w-3.5 fill-current" aria-hidden />
          </Button>
        ) : (
          <Button
            type="submit"
            variant="primary"
            disabled={disabled || !value.trim() || tooLong}
            aria-label="Send question"
            className="h-9 w-9 px-0"
          >
            <ArrowUp className="h-4 w-4" aria-hidden />
          </Button>
        )}
      </form>
      <p className={`mx-auto mt-1.5 max-w-[760px] px-2 text-xs ${tooLong ? "text-bad" : "text-faint"}`}>
        {tooLong
          ? `That's ${integer(value.length)} characters. The limit is ${integer(MAX_LEN)}.`
          : busy
            ? "Working on it. Stop cancels the question without keeping it."
            : "Enter to send, Shift+Enter for a new line."}
      </p>
    </div>
  );
}
