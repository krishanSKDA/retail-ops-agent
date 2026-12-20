import { useCallback, useEffect, useState } from "react";
import Shell, { PAGE_TITLES } from "./components/Shell";
import { api } from "./lib/api";
import { useAsync, useRoute, useTheme } from "./lib/hooks";
import AssistantPage from "./pages/AssistantPage";
import InvoicesPage from "./pages/InvoicesPage";
import OverviewPage from "./pages/OverviewPage";
import ToolsPage from "./pages/ToolsPage";

export default function App() {
  const [route, navigate, param] = useRoute();
  const [theme, setTheme] = useTheme();
  const health = useAsync(api.health);
  const toReview = useAsync(() => api.invoices("needs_review"));
  // A question handed from another page (e.g. "Get a briefing" on Overview) for the assistant to ask.
  const [draft, setDraft] = useState<string | null>(null);

  useEffect(() => {
    document.title = `${PAGE_TITLES[route]} – Retail Ops Console`;
  }, [route]);

  const ask = useCallback(
    (question: string) => {
      setDraft(question);
      navigate("assistant");
    },
    [navigate],
  );

  const openInvoice = route === "invoices" && param && /^\d+$/.test(param) ? Number(param) : null;

  return (
    <Shell
      route={route}
      onNavigate={navigate}
      health={health.data}
      healthError={health.error}
      theme={theme}
      onTheme={setTheme}
      badges={{ invoices: toReview.data?.counts.needs_review }}
    >
      {/* Pages stay mounted so switching keeps the conversation and tool results. */}
      <div hidden={route !== "overview"} className="h-full">
        <OverviewPage active={route === "overview"} currency={health.data?.currency ?? "USD"} onAsk={ask} />
      </div>
      <div hidden={route !== "invoices"} className="h-full">
        <InvoicesPage
          openId={openInvoice}
          onOpen={(id) => navigate("invoices", id)}
          onChanged={toReview.reload}
        />
      </div>
      <div hidden={route !== "assistant"} className="h-full">
        <AssistantPage health={health.data} draft={draft} onDraftTaken={() => setDraft(null)} />
      </div>
      <div hidden={route !== "tools"} className="h-full">
        <ToolsPage />
      </div>
    </Shell>
  );
}
