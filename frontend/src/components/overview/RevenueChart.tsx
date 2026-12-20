import { useId, useLayoutEffect, useMemo, useRef, useState } from "react";
import { compactMoney, integer, money, shortDate, weekdayDate } from "../../lib/format";
import type { TrendPoint } from "../../types";

const MIN_HEIGHT = 248;
const M = { top: 12, right: 12, bottom: 28, left: 52 };

function niceMax(v: number): number {
  if (v <= 0) return 100;
  const mag = 10 ** Math.floor(Math.log10(v));
  const step = [1, 2, 2.5, 5, 10].find((s) => (s * mag * 4) >= v) ?? 10;
  return step * mag * 4;
}

/** Rounded data-end (4px), square at the baseline. */
function barPath(x: number, y: number, w: number, h: number): string {
  const r = Math.min(4, w / 2, h);
  return `M${x},${y + h}V${y + r}Q${x},${y} ${x + r},${y}H${x + w - r}Q${x + w},${y} ${x + w},${y + r}V${y + h}Z`;
}

export default function RevenueChart({ points, currency }: { points: TrendPoint[]; currency: string }) {
  const wrapRef = useRef<HTMLDivElement>(null);
  const [size, setSize] = useState({ width: 640, height: MIN_HEIGHT });
  const [active, setActive] = useState<number | null>(null);
  const patternId = useId();
  const { width } = size;
  const HEIGHT = size.height;

  // The chart fills whatever space its panel gives it (at least MIN_HEIGHT tall). Measure once
  // before paint, then follow resizes.
  useLayoutEffect(() => {
    const el = wrapRef.current;
    if (!el) return;
    const measure = (w: number, h: number) =>
      setSize((s) => {
        const next = { width: Math.max(280, Math.floor(w)), height: Math.max(MIN_HEIGHT, Math.floor(h)) };
        return next.width === s.width && next.height === s.height ? s : next;
      });
    const rect = el.getBoundingClientRect();
    measure(rect.width, rect.height);
    const ro = new ResizeObserver(([entry]) => measure(entry.contentRect.width, entry.contentRect.height));
    ro.observe(el);
    return () => ro.disconnect();
  }, []);

  const complete = points.filter((p) => !p.partial);
  const lastWeek = complete.slice(-7);
  const avg = lastWeek.length ? lastWeek.reduce((s, p) => s + p.revenue, 0) / lastWeek.length : 0;

  const geo = useMemo(() => {
    const innerW = width - M.left - M.right;
    const innerH = HEIGHT - M.top - M.bottom;
    const yMax = niceMax(Math.max(avg, ...points.map((p) => p.revenue)));
    const band = innerW / Math.max(points.length, 1);
    const barW = Math.min(24, Math.max(3, band * 0.68)); // capped, with air between neighbours
    const y = (v: number) => M.top + innerH - (v / yMax) * innerH;
    const ticks = [0, 0.25, 0.5, 0.75, 1].map((f) => f * yMax);
    const labelEvery = Math.max(1, Math.ceil(points.length / Math.floor(innerW / 64)));
    return { innerW, innerH, yMax, band, barW, y, ticks, labelEvery };
  }, [width, HEIGHT, points, avg]);

  const onPointer = (clientX: number) => {
    const rect = wrapRef.current?.getBoundingClientRect();
    if (!rect || rect.width === 0) return;
    const x = (clientX - rect.left) * (width / rect.width); // pointer in chart coordinates
    const i = Math.floor((x - M.left) / geo.band);
    setActive(i >= 0 && i < points.length ? i : null);
  };
  // Ratio of rendered pixels to chart units: 1 normally, other values only if a resize is pending.
  const scale = wrapRef.current?.clientWidth ? wrapRef.current.clientWidth / width : 1;

  const onKey = (e: React.KeyboardEvent) => {
    if (e.key === "ArrowRight" || e.key === "ArrowLeft") {
      e.preventDefault();
      setActive((cur) => {
        const start = cur ?? points.length - 1;
        return Math.min(points.length - 1, Math.max(0, start + (e.key === "ArrowRight" ? 1 : -1)));
      });
    } else if (e.key === "Home") setActive(0);
    else if (e.key === "End") setActive(points.length - 1);
    else if (e.key === "Escape") setActive(null);
  };

  const activePoint = active !== null ? points[active] : null;
  const tipX = active !== null ? M.left + geo.band * active + geo.band / 2 : 0;
  const total = complete.reduce((s, p) => s + p.revenue, 0);

  return (
    <div className="flex h-full flex-col gap-3">
      <div className="flex flex-wrap items-center gap-x-5 gap-y-1 text-xs text-muted">
        {avg > 0 && (
          <span className="inline-flex items-center gap-2">
            <svg width="22" height="6" aria-hidden>
              <line x1="0" x2="22" y1="3" y2="3" stroke="var(--muted)" strokeWidth="1.5" strokeDasharray="6 4" />
            </svg>
            7-day average <span className="font-medium tabular-nums text-ink">{money(avg, currency, { cents: false })}</span>
          </span>
        )}
        <span className="inline-flex items-center gap-2">
          <svg width="10" height="10" aria-hidden>
            <rect width="10" height="10" rx="2" fill={`url(#${patternId})`} />
          </svg>
          Today, still in progress
        </span>
      </div>
    <div ref={wrapRef} className="relative min-h-[248px] flex-1 overflow-hidden select-none">
      <svg
        width="100%"
        height="100%"
        viewBox={`0 0 ${width} ${HEIGHT}`}
        role="img"
        tabIndex={0}
        aria-label={`Daily revenue for the last ${points.length} days. Complete days total ${money(total, currency, { cents: false })}; 7-day average ${money(avg, currency, { cents: false })}. Use left and right arrow keys to read each day.`}
        className="absolute inset-0 block touch-none rounded-md"
        onPointerMove={(e) => onPointer(e.clientX)}
        onPointerDown={(e) => onPointer(e.clientX)}
        onPointerLeave={() => setActive(null)}
        onKeyDown={onKey}
        onBlur={() => setActive(null)}
      >
        <defs>
          {/* Today is still in progress: hatched, so it reads as partial without relying on color. */}
          <pattern id={patternId} width="5" height="5" patternUnits="userSpaceOnUse" patternTransform="rotate(45)">
            <rect width="5" height="5" fill="var(--data)" opacity="0.25" />
            <line x1="0" y1="0" x2="0" y2="5" stroke="var(--data)" strokeWidth="2.5" />
          </pattern>
        </defs>

        {geo.ticks.map((t) => (
          <g key={t}>
            <line x1={M.left} x2={width - M.right} y1={geo.y(t)} y2={geo.y(t)} stroke="var(--grid)" strokeWidth="1" />
            <text
              x={M.left - 8}
              y={geo.y(t)}
              textAnchor="end"
              dominantBaseline="middle"
              className="fill-muted text-[11px] tabular-nums"
            >
              {compactMoney(t, currency)}
            </text>
          </g>
        ))}

        {points.map((p, i) => {
          const x = M.left + geo.band * i + (geo.band - geo.barW) / 2;
          const yTop = geo.y(p.revenue);
          const h = Math.max(0, M.top + geo.innerH - yTop);
          const dim = active !== null && active !== i;
          return (
            <path
              key={p.date}
              d={barPath(x, yTop, geo.barW, h)}
              fill={p.partial ? `url(#${patternId})` : "var(--data)"}
              opacity={dim ? 0.45 : 1}
              style={{
                transformOrigin: `0 ${M.top + geo.innerH}px`,
                animation: `grow-up 520ms cubic-bezier(.2,.7,.2,1) ${i * 12}ms both`,
                transition: "opacity 120ms",
              }}
            />
          );
        })}

        {avg > 0 && (
          <line
            x1={M.left}
            x2={width - M.right}
            y1={geo.y(avg)}
            y2={geo.y(avg)}
            stroke="var(--muted)"
            strokeWidth="1.5"
            strokeDasharray="6 4"
            pointerEvents="none"
          />
        )}

        {points.map((p, i) =>
          i % geo.labelEvery === (points.length - 1) % geo.labelEvery ? (
            <text
              key={p.date}
              x={M.left + geo.band * i + geo.band / 2}
              y={HEIGHT - 8}
              textAnchor="middle"
              className="fill-muted text-[11px]"
            >
              {p.partial ? "Today" : shortDate(p.date)}
            </text>
          ) : null,
        )}

        {activePoint && (
          <line
            x1={tipX}
            x2={tipX}
            y1={M.top}
            y2={M.top + geo.innerH}
            stroke="var(--line-strong)"
            strokeWidth="1"
            pointerEvents="none"
          />
        )}
      </svg>

      {activePoint && (
        <div
          role="status"
          className="pointer-events-none absolute top-1 z-10 min-w-36 rounded-md border border-line bg-panel px-3 py-2 text-xs shadow-[0_4px_16px_rgb(0_0_0/0.08)]"
          style={{
            left: Math.min(Math.max(tipX * scale - 72, 0), width * scale - 156),
          }}
        >
          <p className="narrow text-base font-semibold tabular-nums">{money(activePoint.revenue, currency)}</p>
          <p className="text-muted">
            {integer(activePoint.transactions)} sales on {weekdayDate(activePoint.date)}
          </p>
          {activePoint.partial && <p className="mt-1 text-faint">Today, still in progress</p>}
        </div>
      )}
    </div>
    </div>
  );
}

export function RevenueTable({ points, currency }: { points: TrendPoint[]; currency: string }) {
  return (
    <div className="max-h-[248px] overflow-auto rounded-md border border-line">
      <table className="w-full text-left text-[13px]">
        <thead className="sticky top-0 bg-well text-muted">
          <tr>
            <th className="px-3 py-2 font-medium">Date</th>
            <th className="px-3 py-2 text-right font-medium">Revenue</th>
            <th className="px-3 py-2 text-right font-medium">Sales</th>
          </tr>
        </thead>
        <tbody className="divide-y divide-line">
          {[...points].reverse().map((p) => (
            <tr key={p.date}>
              <td className="px-3 py-1.5">
                {weekdayDate(p.date)}
                {p.partial && <span className="ml-2 text-faint">so far</span>}
              </td>
              <td className="px-3 py-1.5 text-right tabular-nums">{money(p.revenue, currency)}</td>
              <td className="px-3 py-1.5 text-right tabular-nums">{integer(p.transactions)}</td>
            </tr>
          ))}
        </tbody>
      </table>
    </div>
  );
}
