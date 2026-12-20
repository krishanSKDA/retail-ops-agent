import { useEffect, useState } from "react";
import { CheckCircle2, Lock, Play, XCircle } from "lucide-react";
import DataView, { JsonBlock } from "../components/tools/DataView";
import SchemaForm, { defaultValues, toArguments, type FormValues } from "../components/tools/SchemaForm";
import { Badge, Button, ErrorNotice, Panel, Skeleton, Spinner } from "../components/ui";
import { api } from "../lib/api";
import { humanize, seconds } from "../lib/format";
import { useAsync } from "../lib/hooks";
import type { ToolCallResult, ToolInfo } from "../types";

type Mode = "form" | "json";
type Outcome = ToolCallResult | { requestError: string };

const failed = (o: Outcome) => "requestError" in o || o.is_error;

export default function ToolsPage() {
  const tools = useAsync(api.tools);
  const [selected, setSelected] = useState<string | null>(null);
  const [values, setValues] = useState<Record<string, FormValues>>({});
  const [rawArgs, setRawArgs] = useState("{}");
  const [mode, setMode] = useState<Mode>("form");
  const [results, setResults] = useState<Record<string, Outcome>>({});
  const [running, setRunning] = useState(false);

  useEffect(() => {
    if (!tools.data) return;
    setValues((v) => ({ ...Object.fromEntries(tools.data!.map((t) => [t.name, defaultValues(t)])), ...v }));
    setSelected((s) => s ?? tools.data![0]?.name ?? null);
  }, [tools.data]);

  const tool = tools.data?.find((t) => t.name === selected);
  const result = tool ? results[tool.name] : undefined;

  const switchMode = (next: Mode) => {
    if (next === "json" && tool) setRawArgs(JSON.stringify(toArguments(tool, values[tool.name] ?? {}), null, 2));
    setMode(next);
  };

  const run = async (t: ToolInfo) => {
    let args: Record<string, unknown>;
    if (mode === "json") {
      try {
        args = JSON.parse(rawArgs || "{}");
      } catch (e) {
        setResults((r) => ({ ...r, [t.name]: { requestError: `The JSON isn't valid: ${(e as Error).message}` } }));
        return;
      }
    } else {
      args = toArguments(t, values[t.name] ?? {});
    }
    setRunning(true);
    try {
      const res = await api.callTool(t.name, args);
      setResults((r) => ({ ...r, [t.name]: res }));
    } catch (e) {
      setResults((r) => ({ ...r, [t.name]: { requestError: (e as Error).message } }));
    } finally {
      setRunning(false);
    }
  };

  return (
    <div className="mx-auto max-w-[1240px] space-y-5 px-4 py-5 md:px-8 md:py-7">
      <header>
        <h1 className="narrow text-[28px] font-semibold leading-none tracking-tight">Tools</h1>
        <p className="mt-1.5 max-w-3xl text-sm text-muted">
          The same MCP tools the assistant uses. Run one directly to check its result; this costs no tokens.
        </p>
      </header>

      {tools.error ? (
        <ErrorNotice title="Couldn't load the tools" error={tools.error} onRetry={tools.reload} />
      ) : (
        <div className="grid gap-5 lg:grid-cols-[260px_minmax(0,1fr)]">
          <nav aria-label="Tools" className="lg:sticky lg:top-5 lg:self-start">
            <ul className="flex gap-1 overflow-x-auto rounded-[10px] border border-line bg-panel p-1.5 lg:flex-col">
              {!tools.data
                ? [0, 1, 2, 3, 4].map((i) => (
                    <li key={i}>
                      <Skeleton className="h-9 w-40 lg:w-full" />
                    </li>
                  ))
                : tools.data.map((t) => {
                    const active = t.name === selected;
                    const outcome = results[t.name];
                    return (
                      <li key={t.name}>
                        <button
                          type="button"
                          onClick={() => setSelected(t.name)}
                          aria-current={active ? "true" : undefined}
                          className={`flex w-full items-center justify-between gap-3 whitespace-nowrap rounded-md px-3 py-2 text-left text-sm transition-colors ${
                            active ? "bg-accent-soft font-medium text-ink" : "text-muted hover:bg-well hover:text-ink"
                          }`}
                        >
                          {humanize(t.name)}
                          {outcome &&
                            (failed(outcome) ? (
                              <XCircle className="h-3.5 w-3.5 text-bad" aria-label="Last run failed" />
                            ) : (
                              <CheckCircle2 className="h-3.5 w-3.5 text-good" aria-label="Last run succeeded" />
                            ))}
                        </button>
                      </li>
                    );
                  })}
            </ul>
          </nav>

          {tool ? (
            <div className="min-w-0 space-y-5">
              <Panel
                title={
                  <span className="flex flex-wrap items-center gap-2">
                    <span className="font-mono text-[15px] font-medium" style={{ fontStretch: "100%" }}>
                      {tool.name}
                    </span>
                    {tool.read_only && (
                      <Badge tone="good">
                        <Lock className="h-3 w-3" aria-hidden />
                        Read-only
                      </Badge>
                    )}
                  </span>
                }
                description={<span className="whitespace-pre-line">{tool.description}</span>}
              >
                <form
                  noValidate
                  onSubmit={(e) => {
                    e.preventDefault();
                    run(tool);
                  }}
                  className="space-y-5"
                >
                  <div role="tablist" aria-label="Input mode" className="flex gap-4 border-b border-line text-[13px]">
                    {(["form", "json"] as const).map((m) => (
                      <button
                        key={m}
                        type="button"
                        role="tab"
                        aria-selected={mode === m}
                        onClick={() => switchMode(m)}
                        className={`-mb-px border-b-2 pb-2 font-medium transition-colors ${
                          mode === m ? "border-accent text-ink" : "border-transparent text-muted hover:text-ink"
                        }`}
                      >
                        {m === "form" ? "Inputs" : "Raw JSON"}
                      </button>
                    ))}
                  </div>

                  {mode === "form" ? (
                    <SchemaForm
                      tool={tool}
                      values={values[tool.name] ?? {}}
                      onChange={(v) => setValues((all) => ({ ...all, [tool.name]: v }))}
                    />
                  ) : (
                    <div className="space-y-1.5">
                      <textarea
                        aria-label="Arguments as JSON"
                        value={rawArgs}
                        onChange={(e) => setRawArgs(e.target.value)}
                        rows={7}
                        spellCheck={false}
                        className="w-full rounded-md border border-line-strong bg-well p-3 font-mono text-xs text-ink outline-none focus:border-accent focus:ring-3 focus:ring-accent-soft"
                      />
                      <p className="text-xs text-muted">
                        Sent exactly as written, so you can test how the server handles invalid input.
                      </p>
                    </div>
                  )}

                  <div className="flex flex-wrap items-center gap-2">
                    <Button type="submit" variant="primary" disabled={running}>
                      {running ? <Spinner /> : <Play className="h-4 w-4" aria-hidden />}
                      {running ? "Running" : "Run tool"}
                    </Button>
                    <Button
                      variant="ghost"
                      onClick={() => {
                        setValues((all) => ({ ...all, [tool.name]: defaultValues(tool) }));
                        setRawArgs("{}");
                      }}
                    >
                      Reset inputs
                    </Button>
                  </div>
                </form>
              </Panel>

              {result && <ResultPanel result={result} />}
            </div>
          ) : (
            !tools.data && <Skeleton className="h-72" />
          )}
        </div>
      )}
    </div>
  );
}

function ResultPanel({ result }: { result: Outcome }) {
  if ("requestError" in result) {
    return <ErrorNotice title="The request didn't reach the tool" error={result.requestError} />;
  }
  return (
    <Panel
      title={
        <span className="flex items-center gap-2">
          {result.is_error ? (
            <XCircle className="h-4 w-4 text-bad" aria-hidden />
          ) : (
            <CheckCircle2 className="h-4 w-4 text-good" aria-hidden />
          )}
          {result.is_error ? "The tool returned an error" : "Result"}
        </span>
      }
      actions={<span className="text-[13px] tabular-nums text-muted">{seconds(result.duration_ms)}</span>}
    >
      {result.is_error || result.structured_content == null ? (
        <JsonBlock value={result.text} />
      ) : (
        <DataView value={result.structured_content} />
      )}
    </Panel>
  );
}
