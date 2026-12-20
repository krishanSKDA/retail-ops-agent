import { useCallback, useEffect, useState } from "react";

// ---------- Hash routing (works when FastAPI serves the built app as static files) ----------

export type Route = "overview" | "invoices" | "assistant" | "tools";
const ROUTES: Route[] = ["overview", "invoices", "assistant", "tools"];

/** "#/invoices/12" -> { route: "invoices", param: "12" } */
function readRoute(): { route: Route; param: string | null } {
  const [r, param] = window.location.hash.replace(/^#\/?/, "").split("/");
  return { route: ROUTES.includes(r as Route) ? (r as Route) : "overview", param: param || null };
}

export function useRoute(): [Route, (r: Route, param?: string | number | null) => void, string | null] {
  const [state, setState] = useState(readRoute);
  useEffect(() => {
    const onHash = () => setState(readRoute());
    window.addEventListener("hashchange", onHash);
    return () => window.removeEventListener("hashchange", onHash);
  }, []);
  const navigate = useCallback((r: Route, param?: string | number | null) => {
    window.location.hash = param != null ? `/${r}/${param}` : `/${r}`;
  }, []);
  return [state.route, navigate, state.param];
}

// ---------- Theme ----------

export type ThemePref = "system" | "light" | "dark";

function applyTheme(pref: ThemePref) {
  const dark = pref === "dark" || (pref === "system" && matchMedia("(prefers-color-scheme: dark)").matches);
  document.documentElement.dataset.theme = dark ? "dark" : "light";
}

export function useTheme(): [ThemePref, (p: ThemePref) => void] {
  const [pref, setPref] = useState<ThemePref>(() => (storage.get("theme") as ThemePref) || "system");
  useEffect(() => {
    applyTheme(pref);
    storage.set("theme", pref);
    if (pref !== "system") return;
    const mq = matchMedia("(prefers-color-scheme: dark)");
    const onChange = () => applyTheme("system");
    mq.addEventListener("change", onChange);
    return () => mq.removeEventListener("change", onChange);
  }, [pref]);
  return [pref, setPref];
}

// ---------- Data loading ----------

export interface AsyncState<T> {
  data: T | null;
  error: Error | null;
  loading: boolean;
  reload: () => void;
}

export function useAsync<T>(load: () => Promise<T>, deps: unknown[] = []): AsyncState<T> {
  const [data, setData] = useState<T | null>(null);
  const [error, setError] = useState<Error | null>(null);
  const [loading, setLoading] = useState(true);
  const [nonce, setNonce] = useState(0);

  useEffect(() => {
    let cancelled = false;
    setLoading(true);
    load().then(
      (d) => {
        if (!cancelled) {
          setData(d);
          setError(null);
          setLoading(false);
        }
      },
      (e: Error) => {
        if (!cancelled) {
          setError(e);
          setLoading(false);
        }
      },
    );
    return () => {
      cancelled = true;
    };
    // `load` is intentionally not a dependency: callers pass the values it depends on in `deps`.
  }, [...deps, nonce]);

  const reload = useCallback(() => setNonce((n) => n + 1), []);
  return { data, error, loading, reload };
}

// ---------- localStorage that never throws (private mode, blocked storage) ----------

export const storage = {
  get(key: string): string | null {
    try {
      return localStorage.getItem(key);
    } catch {
      return null;
    }
  },
  set(key: string, value: string) {
    try {
      localStorage.setItem(key, value);
    } catch {
      // ignore
    }
  },
  remove(key: string) {
    try {
      localStorage.removeItem(key);
    } catch {
      // ignore
    }
  },
};
