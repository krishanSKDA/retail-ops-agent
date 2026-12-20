import { useState } from "react";
import { FileText } from "lucide-react";
import InvoiceReview from "../components/invoices/InvoiceReview";
import { StatusBadge } from "../components/invoices/StatusBadge";
import UploadZone from "../components/invoices/UploadZone";
import { ErrorNotice, Skeleton } from "../components/ui";
import { api } from "../lib/api";
import { money, shortDate } from "../lib/format";
import { useAsync } from "../lib/hooks";
import type { InvoiceStatus } from "../types";

const FILTERS: { value: InvoiceStatus | undefined; label: string }[] = [
  { value: "needs_review", label: "To review" },
  { value: "approved", label: "Approved" },
  { value: "rejected", label: "Rejected" },
  { value: undefined, label: "All" },
];

export default function InvoicesPage({
  openId,
  onOpen,
  onChanged,
}: {
  openId: number | null;
  onOpen: (id: number | null) => void;
  onChanged: () => void;
}) {
  const [filter, setFilter] = useState<InvoiceStatus | undefined>("needs_review");
  const list = useAsync(() => api.invoices(filter), [filter]);

  const changed = () => {
    list.reload();
    onChanged();
  };

  return (
    <div className="mx-auto max-w-[1240px] space-y-5 px-4 py-5 md:px-8 md:py-7">
      {openId !== null ? (
        <InvoiceReview key={openId} id={openId} onBack={() => onOpen(null)} onChanged={changed} />
      ) : (
        <>
          <header>
            <h1 className="narrow text-[28px] font-semibold leading-none tracking-tight">Invoices</h1>
            <p className="mt-1.5 max-w-2xl text-sm text-muted">
              Upload supplier invoices. Each one is read, its lines matched to your products and checked. Stock only
              changes when you approve.
            </p>
          </header>

          <UploadZone onUploaded={changed} onOpen={(id) => onOpen(id)} />

          <section className="rounded-[10px] border border-line bg-panel">
            <div role="tablist" aria-label="Invoice status" className="flex gap-5 overflow-x-auto border-b border-line px-4">
              {FILTERS.map((f) => {
                const count = f.value ? list.data?.counts[f.value] : undefined;
                const active = filter === f.value;
                return (
                  <button
                    key={f.label}
                    role="tab"
                    aria-selected={active}
                    onClick={() => setFilter(f.value)}
                    className={`-mb-px flex items-center gap-1.5 whitespace-nowrap border-b-2 py-3 text-sm font-medium transition-colors ${
                      active ? "border-accent text-ink" : "border-transparent text-muted hover:text-ink"
                    }`}
                  >
                    {f.label}
                    {count !== undefined && count > 0 && (
                      <span className="rounded bg-well px-1.5 text-xs tabular-nums text-muted">{count}</span>
                    )}
                  </button>
                );
              })}
            </div>

            {list.error ? (
              <div className="p-4">
                <ErrorNotice title="Couldn't load invoices" error={list.error} onRetry={list.reload} />
              </div>
            ) : !list.data ? (
              <div className="space-y-2 p-4">
                {[0, 1, 2].map((i) => (
                  <Skeleton key={i} className="h-10" />
                ))}
              </div>
            ) : list.data.invoices.length === 0 ? (
              <div className="flex flex-col items-center gap-2 px-4 py-12 text-center">
                <FileText className="h-8 w-8 text-faint" aria-hidden />
                <p className="font-medium">{filter === "needs_review" ? "Nothing to review" : "No invoices here yet"}</p>
                <p className="max-w-sm text-sm text-muted">
                  {filter === "needs_review"
                    ? "Upload an invoice above. When it's read, it appears here for you to check and approve."
                    : "Invoices appear here once they're reviewed."}
                </p>
              </div>
            ) : (
              <div className="overflow-x-auto">
                <table className="w-full min-w-[640px] text-left text-sm">
                  <thead className="text-[13px] text-muted">
                    <tr className="border-b border-line">
                      <th className="py-2 pl-4 font-medium">Supplier</th>
                      <th className="py-2 font-medium">Invoice</th>
                      <th className="py-2 font-medium">Date</th>
                      <th className="py-2 text-right font-medium">Total</th>
                      <th className="py-2 pl-6 font-medium">Status</th>
                      <th className="py-2 pr-4 text-right font-medium">Uploaded</th>
                    </tr>
                  </thead>
                  <tbody className="divide-y divide-line">
                    {list.data.invoices.map((inv) => (
                      <tr
                        key={inv.id}
                        onClick={() => onOpen(inv.id)}
                        className="cursor-pointer transition-colors hover:bg-well/60"
                      >
                        <td className="py-2.5 pl-4">
                          <a
                            href={`#/invoices/${inv.id}`}
                            onClick={(e) => {
                              e.preventDefault();
                              onOpen(inv.id);
                            }}
                            className="font-medium hover:underline"
                          >
                            {inv.supplier ?? inv.printed_supplier}
                          </a>
                          <span className="block text-xs text-muted">{inv.line_count} lines</span>
                        </td>
                        <td className="py-2.5 font-mono text-[13px]">{inv.invoice_number}</td>
                        <td className="py-2.5 text-muted">{inv.invoice_date ? shortDate(inv.invoice_date) : "—"}</td>
                        <td className="py-2.5 text-right tabular-nums">{money(inv.total ?? 0, inv.currency ?? "USD")}</td>
                        <td className="py-2.5 pl-6">
                          <StatusBadge invoice={inv} />
                        </td>
                        <td className="py-2.5 pr-4 text-right text-muted">
                          {new Date(inv.created_at).toLocaleString(undefined, {
                            month: "short",
                            day: "numeric",
                            hour: "numeric",
                            minute: "2-digit",
                          })}
                        </td>
                      </tr>
                    ))}
                  </tbody>
                </table>
              </div>
            )}
          </section>
        </>
      )}
    </div>
  );
}
