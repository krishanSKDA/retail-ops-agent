import { useState } from "react";
import { Check, ChevronRight, X } from "lucide-react";
import { humanize, seconds } from "../../lib/format";
import type { ToolStep } from "../../types";
import { JsonBlock } from "../tools/DataView";
import { Spinner } from "../ui";

export interface StepState {
  index: number;
  name: string;
  arguments: Record<string, unknown> | string;
  status: "running" | "done" | "error";
  step?: ToolStep;
}

/** Plain-language labels for the POS tools: [while running, when finished]. */
const LABELS: Record<string, [string, string]> = {
  list_low_stock: ["Checking low stock", "Checked low stock"],
  sales_summary: ["Summarizing sales", "Summarized sales"],
  top_products: ["Ranking best sellers", "Ranked best sellers"],
  search_products: ["Searching products", "Searched products"],
  get_product: ["Looking up a product", "Looked up a product"],
  list_suppliers: ["Listing suppliers", "Listed suppliers"],
  list_categories: ["Listing categories", "Listed categories"],
};

function label(name: string, running: boolean): string {
  const l = LABELS[name];
  return l ? l[running ? 0 : 1] : humanize(name);
}

function argSummary(args: Record<string, unknown> | string): string {
  if (typeof args === "string") return args;
  return Object.entries(args)
    .map(([k, v]) => `${k} ${typeof v === "string" ? v : JSON.stringify(v)}`)
    .join(", ");
}

export default function StepList({ steps }: { steps: StepState[] }) {
  if (steps.length === 0) return null;
  return (
    <ol aria-label="Tools used" className="relative space-y-0.5 pl-1">
      {steps.map((s) => (
        <StepRow key={s.index} step={s} />
      ))}
    </ol>
  );
}

function StepRow({ step }: { step: StepState }) {
  const [open, setOpen] = useState(false);
  const running = step.status === "running";
  const done = step.step;
  let output: unknown = done?.output;
  if (done) {
    try {
      output = JSON.parse(done.output);
    } catch {
      // plain-text output (errors)
    }
  }
  const args = argSummary(step.arguments);

  return (
    <li>
      <button
        type="button"
        onClick={() => done && setOpen((o) => !o)}
        disabled={!done}
        aria-expanded={done ? open : undefined}
        className="group flex w-full items-center gap-2.5 rounded-md px-2 py-1.5 text-left text-[13px] transition-colors enabled:hover:bg-well"
      >
        <span
          className={`grid h-5 w-5 shrink-0 place-items-center rounded-full ${
            running ? "text-link" : step.status === "error" ? "bg-bad-soft text-bad" : "bg-good-soft text-good"
          }`}
        >
          {running ? (
            <Spinner className="h-4 w-4" />
          ) : step.status === "error" ? (
            <X className="h-3 w-3" strokeWidth={3} aria-label="Failed" />
          ) : (
            <Check className="h-3 w-3" strokeWidth={3} aria-label="Done" />
          )}
        </span>
        <span className={`shrink-0 font-medium ${running ? "text-ink" : "text-muted group-hover:text-ink"}`}>
          {label(step.name, running)}
          {running && "…"}
        </span>
        {args && <span className="min-w-0 truncate font-mono text-[11px] text-faint">{args}</span>}
        {done && (
          <>
            <span className="ml-auto shrink-0 tabular-nums text-faint">{seconds(done.duration_ms)}</span>
            <ChevronRight
              className={`h-3.5 w-3.5 shrink-0 text-faint transition-transform ${open ? "rotate-90" : ""}`}
              aria-hidden
            />
          </>
        )}
      </button>
      {open && done && (
        <div className="mb-2 ml-9 mt-1 space-y-2">
          <p className="text-xs text-muted">
            Called <span className="font-mono text-ink">{done.name}</span> with
          </p>
          <JsonBlock value={done.arguments} />
          <p className="text-xs text-muted">and sent this result to the model</p>
          <JsonBlock value={output} className="max-h-72" />
        </div>
      )}
    </li>
  );
}
