import { useState } from "react";
import { AlertTriangle, ArrowLeft, Ban, CheckCircle2, CircleAlert, PackagePlus, Pencil, Undo2 } from "lucide-react";
import { api, type LineUpdate } from "../../lib/api";
import { integer, money, seconds, weekdayDate } from "../../lib/format";
import { useAsync } from "../../lib/hooks";
import type { InvoiceDetail, InvoiceIssue, InvoiceLine } from "../../types";
import { Badge, Button, ErrorNotice, Panel, Skeleton, Spinner } from "../ui";
import ProductPicker from "./ProductPicker";
import { StatusBadge } from "./StatusBadge";

const METHOD_LABEL: Record<InvoiceLine["match_method"], string> = {
  sku: "Code match",
  alias: "Learned",
  name: "Name match",
  manual: "Chosen by you",
  charge: "Charge",
  none: "No match",
};

export default function InvoiceReview({
  id,
  onBack,
  onChanged,
}: {
  id: number;
  onBack: () => void;
  onChanged: () => void;
}) {
  const loaded = useAsync(() => api.invoice(id), [id]);
  const [invoice, setInvoice] = useState<InvoiceDetail | null>(null);
  const [busy, setBusy] = useState<string | null>(null);
  const [error, setError] = useState<string | null>(null);
  const [note, setNote] = useState("");
  const [received, setReceived] = useState<InvoiceLine[] | null>(null);

  const inv = invoice ?? (loaded.data?.id === id ? loaded.data : null);
  const cur = inv?.currency ?? "USD";
  const open = inv?.status === "needs_review";

  const act = async (label: string, fn: () => Promise<InvoiceDetail>) => {
    setBusy(label);
    setError(null);
    try {
      const next = await fn();
      setInvoice(next);
      onChanged();
      return next;
    } catch (e) {
      setError((e as Error).message);
      return null;
    } finally {
      setBusy(null);
    }
  };

  const editLine = (line: InvoiceLine, body: LineUpdate) => act(`line-${line.id}`, () => api.updateLine(id, line.id, body));

  const approve = async () => {
    const next = await act("approve", () => api.approveInvoice(id, note || undefined));
    if (next) setReceived(next.lines.filter((l) => !l.ignored && l.product));
  };

  if (loaded.error && !inv) {
    return (
      <div className="space-y-4">
        <BackLink onBack={onBack} />
        <ErrorNotice title="Couldn't open this invoice" error={loaded.error} onRetry={loaded.reload} />
      </div>
    );
  }
  if (!inv) return <Skeleton className="h-[480px]" />;

  const blocking = inv.issues.filter((i) => i.severity === "blocking");
  const warnings = inv.issues.filter((i) => i.severity === "warning");

  return (
    <div className="space-y-5">
      <div className="flex flex-wrap items-start justify-between gap-3">
        <div className="min-w-0">
          <BackLink onBack={onBack} />
          <h1 className="narrow mt-2 text-[26px] font-semibold leading-tight tracking-tight">
            {inv.supplier ?? inv.printed_supplier}
          </h1>
          <p className="mt-1 flex flex-wrap items-center gap-x-3 gap-y-1 text-sm text-muted">
            <span>
              Invoice <span className="font-mono text-ink">{inv.invoice_number}</span>
            </span>
            {inv.invoice_date && <span>{weekdayDate(inv.invoice_date)}</span>}
            <StatusBadge invoice={inv} />
          </p>
        </div>
        {open && (
          <div className="flex flex-wrap items-center gap-2">
            <Button onClick={() => act("reject", () => api.rejectInvoice(id, note || undefined))} disabled={!!busy}>
              {busy === "reject" ? <Spinner /> : <Ban className="h-4 w-4" aria-hidden />}
              Reject
            </Button>
            <Button
              variant="primary"
              onClick={approve}
              disabled={!!busy || blocking.length > 0}
              title={blocking.length ? "Fix the items marked “to fix” first" : undefined}
            >
              {busy === "approve" ? <Spinner /> : <PackagePlus className="h-4 w-4" aria-hidden />}
              Approve and add to stock
            </Button>
          </div>
        )}
      </div>

      {error && <ErrorNotice title="That didn't work" error={error} />}

      {received && <ReceivedNotice lines={received} />}
      {!open && !received && (
        <p className="rounded-lg border border-line bg-panel px-4 py-3 text-sm text-muted">
          {inv.status === "approved" ? "Approved" : "Rejected"}
          {inv.reviewed_at &&
            ` on ${new Date(inv.reviewed_at).toLocaleString(undefined, { dateStyle: "medium", timeStyle: "short" })}`}
          {inv.review_note && <>. Note: “{inv.review_note}”</>}
          {inv.status === "approved" && ". Stock was updated for the matched lines."}
        </p>
      )}

      <div className="grid gap-5 xl:grid-cols-[minmax(0,5fr)_minmax(0,7fr)]">
        <Panel title="Original document" description={inv.file_name} bodyClassName="p-0" className="xl:sticky xl:top-5 xl:self-start">
          <DocumentPreview invoice={inv} />
        </Panel>

        <div className="min-w-0 space-y-5">
          {open && (
            <Panel title="Checks" bodyClassName="p-0">
              {inv.issues.length === 0 ? (
                <p className="flex items-center gap-2 px-4 py-3 text-sm">
                  <CheckCircle2 className="h-4 w-4 text-good" aria-hidden />
                  Everything adds up and every line is matched. Check the lines, then approve.
                </p>
              ) : (
                <ul className="divide-y divide-line">
                  {[...blocking, ...warnings].map((issue, i) => (
                    <li key={i} className="flex items-start gap-2.5 px-4 py-2.5 text-sm">
                      {issue.severity === "blocking" ? (
                        <CircleAlert className="mt-0.5 h-4 w-4 shrink-0 text-bad" aria-label="To fix" />
                      ) : (
                        <AlertTriangle className="mt-0.5 h-4 w-4 shrink-0 text-amber" aria-label="To check" />
                      )}
                      <span>{issue.message}</span>
                    </li>
                  ))}
                </ul>
              )}
            </Panel>
          )}

          <Panel
            title="Lines"
            description={`${inv.lines.length} lines read in ${seconds(inv.extraction_ms)} by ${inv.model}`}
            bodyClassName="p-0"
          >
            <ul className="divide-y divide-line">
              {inv.lines.map((line) => (
                <LineRow
                  key={line.id}
                  line={line}
                  currency={cur}
                  editable={open}
                  busy={busy === `line-${line.id}`}
                  issues={inv.issues.filter((i) => i.line === line.position)}
                  onEdit={(body) => editLine(line, body)}
                />
              ))}
            </ul>
          </Panel>

          <Panel title="Totals" bodyClassName="px-4 py-3">
            <dl className="ml-auto grid max-w-xs grid-cols-[1fr_auto] gap-x-6 gap-y-1 text-sm tabular-nums">
              {inv.subtotal !== null && (
                <>
                  <dt className="text-muted">Subtotal</dt>
                  <dd className="text-right">{money(inv.subtotal, cur)}</dd>
                </>
              )}
              {inv.tax !== null && (
                <>
                  <dt className="text-muted">Tax</dt>
                  <dd className="text-right">{money(inv.tax, cur)}</dd>
                </>
              )}
              <dt className="font-semibold">Total</dt>
              <dd className="narrow text-right text-lg font-semibold">{money(inv.total ?? 0, cur)}</dd>
            </dl>
          </Panel>

          {open && (
            <div className="space-y-1.5">
              <label htmlFor="review-note" className="text-[13px] font-medium">
                Note <span className="font-normal text-faint">(optional, saved with your decision)</span>
              </label>
              <textarea
                id="review-note"
                value={note}
                onChange={(e) => setNote(e.target.value)}
                maxLength={500}
                rows={2}
                placeholder="e.g. Checked against the delivery docket"
                className="w-full rounded-md border border-line-strong bg-panel px-3 py-2 text-sm outline-none focus:border-accent focus:ring-3 focus:ring-accent-soft"
              />
            </div>
          )}
        </div>
      </div>
    </div>
  );
}

function BackLink({ onBack }: { onBack: () => void }) {
  return (
    <button type="button" onClick={onBack} className="inline-flex items-center gap-1.5 text-sm text-muted hover:text-ink">
      <ArrowLeft className="h-4 w-4" aria-hidden />
      All invoices
    </button>
  );
}

function DocumentPreview({ invoice }: { invoice: InvoiceDetail }) {
  const url = api.invoiceFileUrl(invoice.id);
  if (invoice.media_type === "application/pdf") {
    return <iframe src={url} title={`Invoice ${invoice.invoice_number}`} className="h-[70vh] min-h-[420px] w-full rounded-b-[10px] bg-well" />;
  }
  return (
    <a href={url} target="_blank" rel="noreferrer" className="block max-h-[70vh] overflow-auto rounded-b-[10px] bg-well">
      <img src={url} alt={`Invoice ${invoice.invoice_number}`} className="w-full" />
    </a>
  );
}

function LineRow({
  line,
  currency,
  editable,
  busy,
  issues,
  onEdit,
}: {
  line: InvoiceLine;
  currency: string;
  editable: boolean;
  busy: boolean;
  issues: InvoiceIssue[];
  onEdit: (body: LineUpdate) => Promise<unknown>;
}) {
  const [picking, setPicking] = useState(false);
  const flagged = issues.some((i) => i.severity === "blocking") ? "blocking" : issues.length ? "warning" : undefined;
  // The unmatched message duplicates the "No product matched" label shown in the row itself.
  const notes = issues.filter((i) => i.code !== "line_unmatched");
  const edge = flagged === "blocking" ? "bg-bad" : flagged === "warning" ? "bg-amber" : "bg-transparent";

  return (
    <li className={`relative px-4 py-3 ${line.ignored ? "bg-well/50" : ""}`}>
      <span className={`absolute inset-y-0 left-0 w-1 ${edge}`} aria-hidden />
      <div className="flex flex-wrap items-start gap-x-4 gap-y-2">
        <div className="min-w-0 flex-1 basis-56">
          <p className={`text-sm font-medium ${line.ignored ? "text-muted" : ""}`}>{line.description}</p>
          <p className="mt-0.5 flex flex-wrap gap-x-3 text-xs text-muted">
            {line.supplier_code && <span className="font-mono">{line.supplier_code}</span>}
            <span className="tabular-nums">
              {integer(line.quantity)} × {money(line.unit_price ?? 0, currency)} ={" "}
              <span className="text-ink">{money(line.line_total ?? 0, currency)}</span>
            </span>
          </p>
        </div>

        <div className="min-w-0 flex-1 basis-56">
          {line.ignored ? (
            <p className="text-sm text-muted">Not stock{line.match_method === "charge" ? ": a charge, set aside automatically" : ""}</p>
          ) : line.product ? (
            <>
              <p className="text-sm">
                <span className="font-mono text-[11px] text-muted">{line.product.sku}</span>{" "}
                <span className="font-medium">{line.product.name}</span>
              </p>
              <p className="mt-0.5 flex flex-wrap items-center gap-2 text-xs text-muted">
                <Badge tone={line.match_status === "suggested" ? "amber" : line.match_method === "manual" ? "accent" : "neutral"}>
                  {line.match_status === "suggested" ? "Best guess, confirm" : METHOD_LABEL[line.match_method]}
                </Badge>
                {line.match_method === "name" && <span>{Math.round(line.match_confidence * 100)}% confident</span>}
                <span>{integer(line.product.stock_qty)} in stock</span>
              </p>
            </>
          ) : (
            <p className="flex items-center gap-1.5 text-sm font-medium text-bad">
              <CircleAlert className="h-4 w-4" aria-hidden />
              No product matched
            </p>
          )}
        </div>

        {editable && (
          <div className="flex shrink-0 items-center gap-1">
            {busy && <Spinner className="h-4 w-4 text-faint" />}
            {!line.ignored && (
              <>
                {line.match_status === "suggested" && line.product && (
                  <Button size="sm" variant="secondary" onClick={() => onEdit({ product_id: line.product!.id })} disabled={busy}>
                    <CheckCircle2 className="h-3.5 w-3.5" aria-hidden />
                    Confirm
                  </Button>
                )}
                <Button size="sm" variant="ghost" onClick={() => setPicking((p) => !p)} disabled={busy}>
                  <Pencil className="h-3.5 w-3.5" aria-hidden />
                  {line.product ? "Change" : "Choose product"}
                </Button>
              </>
            )}
            <Button size="sm" variant="ghost" onClick={() => onEdit({ ignored: !line.ignored })} disabled={busy}>
              {line.ignored ? <Undo2 className="h-3.5 w-3.5" aria-hidden /> : <Ban className="h-3.5 w-3.5" aria-hidden />}
              {line.ignored ? "Count as stock" : "Not stock"}
            </Button>
          </div>
        )}
      </div>

      {editable && notes.length > 0 && (
        <ul className="mt-2 space-y-0.5">
          {notes.map((n) => (
            <li key={n.code} className="flex items-start gap-1.5 text-xs text-amber-ink">
              <AlertTriangle className="mt-px h-3.5 w-3.5 shrink-0" aria-hidden />
              {n.message.replace(/^Line \d+: /, "")}
            </li>
          ))}
        </ul>
      )}

      {picking && (
        <div className="mt-3">
          <ProductPicker
            suggestions={line.alternatives}
            initialQuery={line.description}
            onCancel={() => setPicking(false)}
            onPick={async (productId) => {
              setPicking(false);
              await onEdit({ product_id: productId });
            }}
          />
        </div>
      )}
    </li>
  );
}

function ReceivedNotice({ lines }: { lines: InvoiceLine[] }) {
  return (
    <div role="status" className="rounded-lg border border-good/30 bg-good-soft px-4 py-3 text-sm">
      <p className="flex items-center gap-2 font-medium">
        <CheckCircle2 className="h-4 w-4 text-good" aria-hidden />
        Approved. Stock updated for {lines.length} {lines.length === 1 ? "product" : "products"}.
      </p>
      <ul className="mt-2 space-y-0.5 pl-6 text-muted">
        {lines.map((l) => (
          <li key={l.id}>
            +{integer(l.quantity)} {l.product!.name}, now <span className="tabular-nums text-ink">{integer(l.product!.stock_qty)}</span> in stock
          </li>
        ))}
      </ul>
    </div>
  );
}
