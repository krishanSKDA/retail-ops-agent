const moneyFormatters = new Map<string, Intl.NumberFormat>();

export function money(value: number, currency = "USD", opts: { cents?: boolean } = {}): string {
  const key = `${currency}-${opts.cents ?? true}`;
  let f = moneyFormatters.get(key);
  if (!f) {
    f = new Intl.NumberFormat(undefined, {
      style: "currency",
      currency,
      minimumFractionDigits: opts.cents === false ? 0 : 2,
      maximumFractionDigits: opts.cents === false ? 0 : 2,
    });
    moneyFormatters.set(key, f);
  }
  return f.format(value);
}

/** Axis ticks: in full under 10,000, compact above (1.2K, 45K). */
export function compactMoney(value: number, currency = "USD"): string {
  if (Math.abs(value) < 10_000) return money(value, currency, { cents: false });
  return new Intl.NumberFormat(undefined, {
    style: "currency",
    currency,
    notation: "compact",
    maximumFractionDigits: 1,
  }).format(value);
}

export const integer = (v: number) => new Intl.NumberFormat().format(v);

export function signedPct(v: number): string {
  return `${v > 0 ? "+" : v < 0 ? "−" : ""}${Math.abs(v).toFixed(1)}%`;
}

export function shortDate(iso: string): string {
  return new Date(`${iso}T00:00:00`).toLocaleDateString(undefined, { month: "short", day: "numeric" });
}

export function weekdayDate(iso: string): string {
  return new Date(`${iso}T00:00:00`).toLocaleDateString(undefined, {
    weekday: "short",
    month: "short",
    day: "numeric",
  });
}

export function seconds(ms: number): string {
  return ms < 1000 ? `${ms} ms` : `${(ms / 1000).toFixed(1)} s`;
}

export function usd(cost: number): string {
  if (cost === 0) return "$0";
  if (cost < 0.01) return `$${cost.toFixed(4)}`;
  return `$${cost.toFixed(3)}`;
}

/** "add_tool_name" -> "Add tool name" for friendlier step labels. */
export function humanize(name: string): string {
  const s = name.replace(/_/g, " ");
  return s.charAt(0).toUpperCase() + s.slice(1);
}
