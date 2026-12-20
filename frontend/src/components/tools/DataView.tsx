import { useState } from "react";

/** Renders tool output as tables (lists of records) and key/value lists, with a raw JSON toggle. */
export default function DataView({ value }: { value: unknown }) {
  const [raw, setRaw] = useState(false);
  const data = unwrap(value);
  return (
    <div className="space-y-3">
      <div className="flex items-center justify-between gap-3">
        <p className="text-[13px] text-muted">{summarize(data)}</p>
        <div role="tablist" aria-label="Result view" className="inline-flex rounded-md border border-line p-0.5 text-xs">
          {(["Table", "JSON"] as const).map((label) => {
            const active = (label === "JSON") === raw;
            return (
              <button
                key={label}
                type="button"
                role="tab"
                aria-selected={active}
                onClick={() => setRaw(label === "JSON")}
                className={`rounded px-2.5 py-1 font-medium ${active ? "bg-well text-ink" : "text-muted hover:text-ink"}`}
              >
                {label}
              </button>
            );
          })}
        </div>
      </div>
      {raw ? <JsonBlock value={value} className="max-h-[480px]" /> : <Node value={data} />}
    </div>
  );
}

export function JsonBlock({ value, className = "" }: { value: unknown; className?: string }) {
  return (
    <pre
      className={`overflow-auto rounded-md border border-line bg-well p-3 font-mono text-xs leading-relaxed text-ink ${className}`}
    >
      {typeof value === "string" ? value : JSON.stringify(value, null, 2)}
    </pre>
  );
}

/** MCP wraps non-object return values (lists, strings) as {"result": ...}. */
function unwrap(value: unknown): unknown {
  if (isRecord(value) && Object.keys(value).length === 1 && "result" in value) return value.result;
  return value;
}

function summarize(data: unknown): string {
  if (Array.isArray(data)) return `${data.length} ${data.length === 1 ? "row" : "rows"}`;
  if (isRecord(data)) return `${Object.keys(data).length} fields`;
  return "Value";
}

function isRecord(v: unknown): v is Record<string, unknown> {
  return typeof v === "object" && v !== null && !Array.isArray(v);
}

function Node({ value }: { value: unknown }) {
  if (Array.isArray(value)) {
    if (value.length === 0) return <p className="text-sm text-muted">No rows returned.</p>;
    if (value.every(isRecord)) return <RecordTable rows={value} />;
    return (
      <ul className="list-inside list-disc text-sm">
        {value.map((v, i) => (
          <li key={i}>{formatScalar(v)}</li>
        ))}
      </ul>
    );
  }
  if (isRecord(value)) {
    const scalars = Object.entries(value).filter(([, v]) => typeof v !== "object" || v === null);
    const nested = Object.entries(value).filter(([, v]) => typeof v === "object" && v !== null);
    return (
      <div className="space-y-4">
        {scalars.length > 0 && (
          <dl className="grid grid-cols-[max-content_1fr] gap-x-6 gap-y-1.5 text-sm">
            {scalars.map(([k, v]) => (
              <div key={k} className="contents">
                <dt className="text-muted">{k}</dt>
                <dd className="tabular-nums">{formatScalar(v)}</dd>
              </div>
            ))}
          </dl>
        )}
        {nested.map(([k, v]) => (
          <section key={k}>
            <h4 className="mb-1.5 text-[13px] font-semibold text-muted">{k}</h4>
            <Node value={v} />
          </section>
        ))}
      </div>
    );
  }
  return <p className="text-sm">{formatScalar(value)}</p>;
}

function RecordTable({ rows }: { rows: Record<string, unknown>[] }) {
  const columns = Array.from(new Set(rows.flatMap((r) => Object.keys(r))));
  return (
    <div className="max-h-[480px] overflow-auto rounded-md border border-line">
      <table className="w-full text-left text-[13px]">
        <thead className="sticky top-0 bg-well text-muted">
          <tr>
            {columns.map((c) => (
              <th key={c} className="whitespace-nowrap px-3 py-2 font-medium">
                {c}
              </th>
            ))}
          </tr>
        </thead>
        <tbody className="divide-y divide-line">
          {rows.map((row, i) => (
            <tr key={i} className="hover:bg-well/60">
              {columns.map((c) => (
                <td
                  key={c}
                  className={`whitespace-nowrap px-3 py-1.5 ${typeof row[c] === "number" ? "text-right tabular-nums" : ""}`}
                >
                  {formatScalar(row[c])}
                </td>
              ))}
            </tr>
          ))}
        </tbody>
      </table>
    </div>
  );
}

function formatScalar(v: unknown): string {
  if (v === null || v === undefined) return "—";
  if (typeof v === "boolean") return v ? "Yes" : "No";
  if (typeof v === "object") return JSON.stringify(v);
  return String(v);
}
