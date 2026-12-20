import type { ReactNode } from "react";
import { Bot, FileText, LayoutGrid, Monitor, Moon, Sun, Wrench } from "lucide-react";
import type { Route, ThemePref } from "../lib/hooks";
import type { Health } from "../types";

const NAV: { route: Route; label: string; icon: typeof Bot; hint: string }[] = [
  { route: "overview", label: "Overview", icon: LayoutGrid, hint: "Sales and stock at a glance" },
  { route: "invoices", label: "Invoices", icon: FileText, hint: "Read, check and approve supplier invoices" },
  { route: "assistant", label: "Assistant", icon: Bot, hint: "Ask questions about your store" },
  { route: "tools", label: "Tools", icon: Wrench, hint: "Run MCP tools directly" },
];

export const PAGE_TITLES: Record<Route, string> = {
  overview: "Overview",
  invoices: "Invoices",
  assistant: "Assistant",
  tools: "Tools",
};

export default function Shell({
  route,
  onNavigate,
  health,
  healthError,
  theme,
  onTheme,
  badges = {},
  children,
}: {
  route: Route;
  onNavigate: (r: Route) => void;
  health: Health | null;
  healthError: Error | null;
  theme: ThemePref;
  onTheme: (t: ThemePref) => void;
  badges?: Partial<Record<Route, number>>;
  children: ReactNode;
}) {
  return (
    <div className="flex h-full flex-col md:flex-row">
      {/* Sidebar on desktop, top bar on mobile */}
      <aside className="flex shrink-0 flex-col border-b border-line bg-bg md:w-60 md:border-b-0 md:border-r">
        <div className="flex items-center gap-2.5 px-4 py-3 md:px-5 md:py-5">
          <Logo />
          <div className="leading-tight">
            <p className="narrow text-[15px] font-bold tracking-tight">Retail Ops</p>
            <p className="text-xs text-muted">Hardware store</p>
          </div>
        </div>

        <nav aria-label="Main" className="flex gap-1 overflow-x-auto px-2 pb-2 md:flex-col md:px-3 md:pb-0">
          {NAV.map(({ route: r, label, icon: Icon, hint }) => {
            const active = r === route;
            return (
              <a
                key={r}
                href={`#/${r}`}
                onClick={(e) => {
                  e.preventDefault();
                  onNavigate(r);
                }}
                aria-current={active ? "page" : undefined}
                title={hint}
                className={`flex items-center gap-2.5 rounded-md px-3 py-2 text-sm font-medium whitespace-nowrap transition-colors ${
                  active ? "bg-panel text-ink shadow-[inset_2px_0_0_var(--accent)] md:shadow-[inset_3px_0_0_var(--accent)]" : "text-muted hover:bg-panel/60 hover:text-ink"
                }`}
              >
                <Icon className={`h-4 w-4 ${active ? "text-link" : ""}`} aria-hidden />
                {label}
                {!!badges[r] && (
                  <span className="ml-auto rounded-full bg-accent px-1.5 text-[11px] font-semibold leading-[18px] text-white tabular-nums">
                    {badges[r]}
                    <span className="sr-only"> waiting</span>
                  </span>
                )}
              </a>
            );
          })}
        </nav>

        <div className="mt-auto hidden space-y-4 px-5 py-5 md:block">
          <ConnectionStatus health={health} error={healthError} />
          <ThemeSwitch value={theme} onChange={onTheme} />
        </div>
      </aside>

      <div className="flex min-h-0 min-w-0 flex-1 flex-col">
        <div className="flex items-center justify-between gap-3 border-b border-line px-4 py-2 md:hidden">
          <ConnectionStatus health={health} error={healthError} compact />
          <ThemeSwitch value={theme} onChange={onTheme} />
        </div>
        <main className="min-h-0 flex-1 overflow-auto">{children}</main>
      </div>
    </div>
  );
}

function Logo() {
  return (
    <svg viewBox="0 0 32 32" className="h-8 w-8 shrink-0" aria-hidden>
      <rect width="32" height="32" rx="7" fill="var(--accent)" />
      <path
        d="M9 22V10h8a4 4 0 0 1 0 8h-8m7 0 5 4"
        stroke="white"
        strokeWidth="2.6"
        fill="none"
        strokeLinecap="round"
        strokeLinejoin="round"
      />
    </svg>
  );
}

function ConnectionStatus({
  health,
  error,
  compact = false,
}: {
  health: Health | null;
  error: Error | null;
  compact?: boolean;
}) {
  if (error) {
    return (
      <div className="flex items-center gap-2 text-xs text-bad">
        <span className="h-2 w-2 rounded-full bg-bad" aria-hidden />
        API offline
      </div>
    );
  }
  if (!health) return <div className="text-xs text-faint">Connecting…</div>;
  return (
    <div className="space-y-1 text-xs">
      <div className="flex items-center gap-2 font-medium">
        <span className="h-2 w-2 rounded-full bg-good" aria-hidden />
        Connected
      </div>
      {!compact && (
        <dl className="grid grid-cols-[auto_1fr] gap-x-3 gap-y-0.5 text-muted">
          <dt>Model</dt>
          <dd className="truncate font-mono text-[11px] text-ink" title={health.model}>
            {health.model}
          </dd>
          <dt>Tools</dt>
          <dd className="text-ink">{health.tools}</dd>
          <dt>Version</dt>
          <dd className="text-ink">{health.version}</dd>
        </dl>
      )}
      {!health.openai_configured && <p className="text-amber-ink">Add OPENAI_API_KEY to enable the assistant</p>}
    </div>
  );
}

function ThemeSwitch({ value, onChange }: { value: ThemePref; onChange: (t: ThemePref) => void }) {
  const options: { v: ThemePref; label: string; icon: typeof Sun }[] = [
    { v: "light", label: "Light theme", icon: Sun },
    { v: "system", label: "Match system theme", icon: Monitor },
    { v: "dark", label: "Dark theme", icon: Moon },
  ];
  return (
    <div role="radiogroup" aria-label="Theme" className="inline-flex rounded-md border border-line bg-panel p-0.5">
      {options.map(({ v, label, icon: Icon }) => (
        <button
          key={v}
          type="button"
          role="radio"
          aria-checked={value === v}
          aria-label={label}
          title={label}
          onClick={() => onChange(v)}
          className={`rounded p-1.5 transition-colors ${value === v ? "bg-well text-ink" : "text-faint hover:text-ink"}`}
        >
          <Icon className="h-3.5 w-3.5" aria-hidden />
        </button>
      ))}
    </div>
  );
}
