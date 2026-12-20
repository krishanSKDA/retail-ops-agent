import { useEffect, useRef, useState } from "react";
import { Search } from "lucide-react";
import { api } from "../../lib/api";
import type { MatchAlternative, ProductHit } from "../../types";
import { Spinner } from "../ui";

interface Option {
  id: number;
  sku: string;
  name: string;
  detail: string;
}

/** Search the catalog to choose a line's product. The matcher's own suggestions are shown first. */
export default function ProductPicker({
  suggestions,
  initialQuery,
  onPick,
  onCancel,
}: {
  suggestions: MatchAlternative[];
  initialQuery: string;
  onPick: (productId: number) => void;
  onCancel: () => void;
}) {
  const [query, setQuery] = useState("");
  const [hits, setHits] = useState<ProductHit[] | null>(null);
  const [loading, setLoading] = useState(false);
  const [active, setActive] = useState(0);
  const inputRef = useRef<HTMLInputElement>(null);

  useEffect(() => inputRef.current?.focus(), []);

  useEffect(() => {
    if (!query.trim()) {
      setHits(null);
      return;
    }
    setLoading(true);
    const t = setTimeout(() => {
      api.products(query).then(
        (r) => {
          setHits(r);
          setLoading(false);
        },
        () => setLoading(false),
      );
    }, 180);
    return () => clearTimeout(t);
  }, [query]);

  const options: Option[] = hits
    ? hits.map((h) => ({ id: h.id, sku: h.sku, name: h.name, detail: `${h.stock_qty} in stock, ${h.supplier}` }))
    : suggestions.map((s) => ({ id: s.product_id, sku: s.sku, name: s.name, detail: `${Math.round(s.score * 100)}% similar` }));

  useEffect(() => setActive(0), [hits]);

  return (
    <div className="rounded-lg border border-line-strong bg-panel p-2 shadow-[0_8px_24px_rgb(0_0_0/0.12)]">
      <div className="flex items-center gap-2 rounded-md border border-line bg-well px-2.5">
        <Search className="h-4 w-4 text-faint" aria-hidden />
        <input
          ref={inputRef}
          value={query}
          onChange={(e) => setQuery(e.target.value)}
          placeholder={`Search products, e.g. “${initialQuery.split(" ").slice(0, 2).join(" ")}”`}
          aria-label="Search products"
          role="combobox"
          aria-expanded="true"
          aria-controls="product-options"
          onKeyDown={(e) => {
            if (e.key === "Escape") onCancel();
            else if (e.key === "ArrowDown") {
              e.preventDefault();
              setActive((a) => Math.min(options.length - 1, a + 1));
            } else if (e.key === "ArrowUp") {
              e.preventDefault();
              setActive((a) => Math.max(0, a - 1));
            } else if (e.key === "Enter" && options[active]) {
              e.preventDefault();
              onPick(options[active].id);
            }
          }}
          className="h-9 flex-1 bg-transparent text-sm outline-none placeholder:text-faint"
        />
        {loading && <Spinner className="h-3.5 w-3.5 text-faint" />}
      </div>
      <p className="px-1.5 pb-1 pt-2 text-xs text-muted">{hits ? "Search results" : "Closest matches"}</p>
      <ul id="product-options" role="listbox" className="max-h-64 overflow-auto">
        {options.length === 0 && <li className="px-2 py-2 text-sm text-muted">No products found.</li>}
        {options.map((o, i) => (
          <li key={o.id} role="option" aria-selected={i === active}>
            <button
              type="button"
              onMouseEnter={() => setActive(i)}
              onClick={() => onPick(o.id)}
              className={`flex w-full items-baseline gap-2 rounded-md px-2 py-1.5 text-left text-sm ${
                i === active ? "bg-accent-soft" : ""
              }`}
            >
              <span className="font-mono text-[11px] text-muted">{o.sku}</span>
              <span className="min-w-0 flex-1 truncate">{o.name}</span>
              <span className="shrink-0 text-xs text-faint">{o.detail}</span>
            </button>
          </li>
        ))}
      </ul>
      <div className="flex justify-end pt-1">
        <button type="button" onClick={onCancel} className="rounded px-2 py-1 text-xs text-muted hover:text-ink">
          Cancel
        </button>
      </div>
    </div>
  );
}
