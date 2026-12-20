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
