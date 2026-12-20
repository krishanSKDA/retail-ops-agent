import { useEffect, useRef, useState } from "react";
import { AlertTriangle, ArrowDownRight, ArrowUpRight, MessageSquare, RotateCw } from "lucide-react";
import RevenueChart, { RevenueTable } from "../components/overview/RevenueChart";
import { Badge, Button, ErrorNotice, Panel, Skeleton } from "../components/ui";
import { api } from "../lib/api";
import { money, integer, signedPct } from "../lib/format";
import { useAsync } from "../lib/hooks";
import type { LowStockItem, Overview, TopProduct } from "../types";

export default function OverviewPage({
  active,
  currency,
  onAsk,
}: {
  active: boolean;
  currency: string;
  onAsk: (question: string) => void;
}) {
  const overview = useAsync(api.overview);
  const [view, setView] = useState<"chart" | "table">("chart");

  // Refresh when the page is opened again, so numbers are current after using other pages.
  const { reload } = overview;
  const wasActive = useRef(active);
  useEffect(() => {
    if (active && !wasActive.current) reload();
    wasActive.current = active;
  }, [active, reload]);

  const data = overview.data;
  const cur = data?.currency ?? currency;

  return (
    <div className="mx-auto max-w-[1240px] space-y-5 px-4 py-5 md:px-8 md:py-7">
      <header className="flex flex-wrap items-end justify-between gap-3">
        <div>
          <h1 className="narrow text-[28px] font-semibold leading-none tracking-tight">Store overview</h1>
          <p className="mt-1.5 text-sm text-muted">
            {data
              ? `Updated ${new Date(data.generated_at).toLocaleTimeString(undefined, { hour: "numeric", minute: "2-digit" })}`
              : "Loading the latest sales and stock"}
          </p>
        </div>
        <div className="flex gap-2">
          <Button onClick={overview.reload} disabled={overview.loading} aria-label="Refresh overview">
            <RotateCw className={`h-4 w-4 ${overview.loading ? "animate-[spin_0.8s_linear_infinite]" : ""}`} aria-hidden />
            Refresh
          </Button>
          <Button variant="primary" onClick={() => onAsk("Give me today's store briefing: sales, trend and what to reorder.")}>
            <MessageSquare className="h-4 w-4" aria-hidden />
            Get a briefing
          </Button>
        </div>
      </header>

      {overview.error && !data ? (
        <ErrorNotice title="Couldn't load the overview" error={overview.error} onRetry={overview.reload} />
      ) : (
        <>
          <KpiStrip data={data} currency={cur} />

          <div className="grid gap-5 xl:grid-cols-[minmax(0,1fr)_360px]">
            <Panel
              title="Daily revenue"
              description="Last 30 days"
              actions={
                <div role="tablist" aria-label="Revenue view" className="inline-flex rounded-md border border-line p-0.5 text-xs">
                  {(["chart", "table"] as const).map((v) => (
                    <button
                      key={v}
                      role="tab"
                      aria-selected={view === v}
                      onClick={() => setView(v)}
                      className={`rounded px-2.5 py-1 font-medium capitalize ${view === v ? "bg-well text-ink" : "text-muted hover:text-ink"}`}
                    >
                      {v}
                    </button>
                  ))}
                </div>
              }
            >
              {!data ? (
                <Skeleton className="h-[248px]" />
              ) : view === "chart" ? (
                <RevenueChart points={data.revenue_trend} currency={cur} />
              ) : (
                <RevenueTable points={data.revenue_trend} currency={cur} />
              )}
            </Panel>

            <AttentionPanel items={data?.urgent_stock} total={data?.kpis.low_stock_count} onAsk={onAsk} />
          </div>

          <TopProductsPanel products={data?.top_products} currency={cur} />
        </>
      )}
    </div>
  );
}

// ---------- KPI strip: one ruled band, not four floating cards ----------

function KpiStrip({ data, currency }: { data: Overview | null; currency: string }) {
  const k = data?.kpis;
  const basketChange =
    k && k.previous_7_days.avg_basket_value
      ? ((k.last_7_days.avg_basket_value - k.previous_7_days.avg_basket_value) / k.previous_7_days.avg_basket_value) * 100
      : null;

  return (
    <section
      aria-label="Key figures"
      className="grid grid-cols-1 gap-px overflow-hidden rounded-[10px] border border-line bg-line sm:grid-cols-2 lg:grid-cols-4"
    >
      <Figure
        label="Revenue today"
        value={k ? money(k.today.revenue, currency) : null}
        context={k ? `${integer(k.today.transactions)} sales so far. Yesterday: ${money(k.yesterday.revenue, currency, { cents: false })}` : null}
      />
      <Figure
        label="Revenue, last 7 days"
        value={k ? money(k.last_7_days.revenue, currency, { cents: false }) : null}
        delta={k?.revenue_change_pct ?? null}
        context="vs the 7 days before"
      />
      <Figure
        label="Average sale, last 7 days"
        value={k ? money(k.last_7_days.avg_basket_value, currency) : null}
        delta={basketChange}
        context="vs the 7 days before"
      />
      <Figure
        label="Products to reorder"
        value={k ? integer(k.low_stock_count) : null}
        context={
          k ? (
            k.stockout_risk_count > 0 ? (
              <span className="inline-flex items-center gap-1 font-medium text-amber-ink">
                <AlertTriangle className="h-3.5 w-3.5" aria-hidden />
                {k.stockout_risk_count} will run out before delivery
              </span>
            ) : (
              `of ${k.product_count} products`
            )
          ) : null
        }
      />
    </section>
  );
}

function Figure({
  label,
  value,
  delta,
  context,
}: {
  label: string;
  value: string | null;
  delta?: number | null;
  context?: React.ReactNode;
}) {
  return (
    <div className="bg-panel px-4 py-4 md:px-5">
      <p className="text-[13px] text-muted">{label}</p>
      {value === null ? (
        <Skeleton className="mt-2 h-8 w-32" />
      ) : (
        <p className="narrow mt-1 text-[30px] font-semibold leading-tight tracking-tight tabular-nums">{value}</p>
      )}
      <div className="mt-1 flex min-h-5 flex-wrap items-center gap-x-2 text-[13px] text-muted">
        {delta !== undefined && delta !== null && <Delta value={delta} />}
        {context}
      </div>
    </div>
  );
}

function Delta({ value }: { value: number }) {
  const up = value >= 0;
  const Icon = up ? ArrowUpRight : ArrowDownRight;
  return (
    <span className={`inline-flex items-center gap-0.5 font-semibold tabular-nums ${up ? "text-good" : "text-bad"}`}>
      <Icon className="h-3.5 w-3.5" aria-hidden />
      <span className="sr-only">{up ? "Up" : "Down"}</span>
      {signedPct(value)}
    </span>
  );
}

// ---------- Needs reordering: shelf tags ----------

function AttentionPanel({
  items,
  total,
  onAsk,
}: {
  items: LowStockItem[] | undefined;
  total: number | undefined;
  onAsk: (q: string) => void;
}) {
  return (
    <Panel
      title="Needs reordering"
      description={total !== undefined ? `${total} products at or below their reorder level` : undefined}
      bodyClassName="flex flex-col"
    >
      {!items ? (
        <div className="space-y-2 p-4">
          {[0, 1, 2].map((i) => (
            <Skeleton key={i} className="h-16" />
          ))}
        </div>
      ) : items.length === 0 ? (
        <p className="p-4 text-sm text-muted">Everything is above its reorder level.</p>
      ) : (
        <ul className="flex-1 space-y-2 p-3">
          {items.map((item) => (
            <ShelfTag key={item.sku} item={item} />
          ))}
        </ul>
      )}
      <div className="border-t border-line p-3">
        <Button
          className="w-full"
          onClick={() => onAsk("What should I reorder today? Group the items by supplier with suggested quantities.")}
        >
          <MessageSquare className="h-4 w-4" aria-hidden />
          Plan orders with the assistant
        </Button>
      </div>
    </Panel>
  );
}

function ShelfTag({ item }: { item: LowStockItem }) {
  const risk = item.stockout_risk;
  const days = item.days_of_stock_left;
  return (
    <li className="relative overflow-hidden rounded-md border border-line bg-panel py-2.5 pl-4 pr-3">
      {/* the tag's coloured edge, like a shelf label */}
      <span className={`absolute inset-y-0 left-0 w-1 ${risk ? "bg-amber" : "bg-line-strong"}`} aria-hidden />
      <div className="flex items-start justify-between gap-3">
        <div className="min-w-0">
          <p className="truncate text-sm font-semibold" title={item.name}>
            {item.name}
          </p>
          <p className="font-mono text-[11px] text-muted">{item.sku}</p>
        </div>
        <div className="shrink-0 text-right">
          <p className="narrow text-lg font-semibold leading-none tabular-nums">{item.stock_qty}</p>
          <p className="text-[11px] text-muted">left of {item.reorder_level}</p>
        </div>
      </div>
      <div className="mt-1.5 space-y-0.5 text-xs">
        {risk ? (
          <p className="flex items-center gap-1 font-medium text-amber-ink">
            <AlertTriangle className="h-3.5 w-3.5 shrink-0" aria-hidden />
            {days === 0 ? "Out of stock" : `Runs out in ${days} days`}. Order today.
          </p>
        ) : (
          <p className="text-muted">{days === null ? "No recent sales" : `About ${days} days of stock left`}</p>
        )}
        <p className="truncate text-muted" title={item.supplier}>
          {item.supplier}, delivers in {item.supplier_lead_time_days} days
        </p>
      </div>
    </li>
  );
}

// ---------- Top products ----------

function TopProductsPanel({ products, currency }: { products: TopProduct[] | undefined; currency: string }) {
  const max = Math.max(1, ...(products ?? []).map((p) => p.revenue));
  return (
    <Panel title="Best sellers" description="Last 7 days, by revenue" bodyClassName="">
      {!products ? (
        <div className="space-y-2 p-4">
          {[0, 1, 2, 3, 4].map((i) => (
            <Skeleton key={i} className="h-7" />
          ))}
        </div>
      ) : (
        <div className="overflow-x-auto">
          <table className="w-full min-w-[560px] text-left text-sm">
            <thead className="text-[13px] text-muted">
              <tr className="border-b border-line">
                <th className="w-10 py-2 pl-4 font-medium">#</th>
                <th className="py-2 font-medium">Product</th>
                <th className="py-2 font-medium">Category</th>
                <th className="py-2 text-right font-medium">Units</th>
                <th className="w-[34%] py-2 pl-6 pr-4 font-medium">Revenue</th>
              </tr>
            </thead>
            <tbody className="divide-y divide-line">
              {products.map((p, i) => (
                <tr key={p.sku}>
                  <td className="py-2.5 pl-4 tabular-nums text-faint">{i + 1}</td>
                  <td className="py-2.5">
                    <span className="block font-medium">{p.name}</span>
                    <span className="block whitespace-nowrap font-mono text-[11px] text-muted">{p.sku}</span>
                  </td>
                  <td className="py-2.5">
                    <Badge>{p.category}</Badge>
                  </td>
                  <td className="py-2.5 text-right tabular-nums">{integer(p.units_sold)}</td>
                  <td className="py-2.5 pl-6 pr-4">
                    <div className="flex items-center gap-3">
                      <div className="h-2 flex-1 rounded-full bg-well">
                        <div className="h-2 rounded-full bg-data" style={{ width: `${(p.revenue / max) * 100}%` }} />
                      </div>
                      <span className="w-24 text-right tabular-nums">{money(p.revenue, currency, { cents: false })}</span>
                    </div>
                  </td>
                </tr>
              ))}
            </tbody>
          </table>
        </div>
      )}
    </Panel>
  );
}
