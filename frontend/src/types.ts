// Mirrors the FastAPI response models in src/retail_ops_agent/api/app.py and services/.

export interface Health {
  status: string;
  version: string;
  uptime_s: number;
  model: string;
  reasoning_effort: string | null;
  openai_configured: boolean;
  cost_tracking: boolean;
  tools: number;
  currency: string;
}

// ---------- Overview ----------

export interface PeriodTotals {
  revenue: number;
  gross_profit: number;
  transactions: number;
  units_sold: number;
  avg_basket_value: number;
}

export interface TrendPoint {
  date: string;
  revenue: number;
  transactions: number;
  partial: boolean;
}

export interface TopProduct {
  sku: string;
  name: string;
  category: string;
  units_sold: number;
  revenue: number;
}

export interface LowStockItem {
  sku: string;
  name: string;
  category: string;
  stock_qty: number;
  reorder_level: number;
  avg_daily_units_sold: number;
  days_of_stock_left: number | null;
  supplier: string;
  supplier_lead_time_days: number;
  stockout_risk: boolean;
}

export interface Overview {
  generated_at: string;
  currency: string;
  kpis: {
    today: PeriodTotals;
    yesterday: PeriodTotals;
    last_7_days: PeriodTotals;
    previous_7_days: PeriodTotals;
    revenue_change_pct: number | null;
    low_stock_count: number;
    stockout_risk_count: number;
    product_count: number;
    inventory_value_at_cost: number;
  };
  revenue_trend: TrendPoint[];
  top_products: TopProduct[];
  urgent_stock: LowStockItem[];
}

// ---------- Invoices ----------

export type InvoiceStatus = "needs_review" | "approved" | "rejected";

export interface InvoiceSummary {
  id: number;
  created_at: string;
  status: InvoiceStatus;
  file_name: string;
  supplier: string | null;
  printed_supplier: string;
  invoice_number: string;
  invoice_date: string | null;
  total: number | null;
  currency: string | null;
  line_count: number;
  blocking_count: number;
  warning_count: number;
}

export interface InvoiceIssue {
  code: string;
  severity: "blocking" | "warning";
  message: string;
  line: number | null;
}

export interface MatchAlternative {
  product_id: number;
  sku: string;
  name: string;
  score: number;
}

export interface InvoiceLine {
  id: number;
  position: number;
  description: string;
  supplier_code: string | null;
  quantity: number;
  unit_price: number | null;
  line_total: number | null;
  product: { id: number; sku: string; name: string; stock_qty: number; cost: number | null } | null;
  match_confidence: number;
  match_method: "alias" | "sku" | "name" | "manual" | "charge" | "none";
  match_status: "matched" | "suggested" | "unmatched" | "charge";
  alternatives: MatchAlternative[];
  ignored: boolean;
}

export interface InvoiceDetail extends InvoiceSummary {
  media_type: string;
  supplier_id: number | null;
  supplier_confidence: number;
  subtotal: number | null;
  tax: number | null;
  issues: InvoiceIssue[];
  ready: boolean;
  model: string;
  input_tokens: number;
  output_tokens: number;
  extraction_ms: number;
  reviewed_at: string | null;
  review_note: string | null;
  lines: InvoiceLine[];
}

export interface ProductHit {
  id: number;
  sku: string;
  name: string;
  category: string;
  stock_qty: number;
  supplier: string;
}

// ---------- Tools ----------

export interface JsonSchemaProperty {
  type?: string;
  title?: string;
  description?: string;
  default?: unknown;
  enum?: string[];
  minimum?: number;
  maximum?: number;
  anyOf?: JsonSchemaProperty[];
}

export interface ToolInfo {
  name: string;
  description: string | null;
  input_schema: { properties?: Record<string, JsonSchemaProperty>; required?: string[] };
  read_only: boolean;
}

export interface ToolCallResult {
  is_error: boolean;
  structured_content: unknown;
  text: string;
  duration_ms: number;
}

// ---------- Chat ----------

export interface ToolStep {
  name: string;
  arguments: Record<string, unknown> | string;
  output: string;
  is_error: boolean;
  duration_ms: number;
}

export interface Usage {
  input_tokens: number;
  output_tokens: number;
  tool_calls: number;
  cost_usd: number | null;
}

export interface TurnOut {
  question: string;
  answer: string;
  steps: ToolStep[];
  usage: Usage;
  duration_ms: number;
}

export interface SessionOut {
  session_id: string;
  turns: TurnOut[];
  session_usage: Usage;
}

export type ChatStreamEvent =
  | { event: "session"; data: { session_id: string } }
  | { event: "tool_start"; data: { index: number; name: string; arguments: Record<string, unknown> | string } }
  | { event: "tool_end"; data: { index: number; step: ToolStep } }
  | { event: "answer"; data: { turn: TurnOut; session_usage: Usage } }
  | { event: "error"; data: { detail: string } };
