import type {
  ChatStreamEvent,
  Health,
  InvoiceDetail,
  InvoiceStatus,
  InvoiceSummary,
  Overview,
  ProductHit,
  SessionOut,
  ToolCallResult,
  ToolInfo,
} from "../types";

export class ApiError extends Error {
  constructor(
    message: string,
    readonly status: number,
    readonly requestId: string | null,
  ) {
    super(message);
  }
}

async function errorFrom(res: Response): Promise<ApiError> {
  let detail = `${res.status} ${res.statusText}`;
  try {
    const body = await res.json();
    if (body?.detail) detail = typeof body.detail === "string" ? body.detail : JSON.stringify(body.detail);
  } catch {
    // no JSON body
  }
  return new ApiError(detail, res.status, res.headers.get("x-request-id"));
}

async function request<T>(path: string, init?: RequestInit): Promise<T> {
  let res: Response;
  try {
    res = await fetch(path, {
      ...init,
      headers: { "Content-Type": "application/json", ...init?.headers },
    });
  } catch {
    throw new ApiError("Can't reach the API. Check that retail-ops-api is running.", 0, null);
  }
  if (!res.ok) throw await errorFrom(res);
  return res.status === 204 ? (undefined as T) : res.json();
}

/** POSTs a chat message and calls onEvent for each server-sent event as it arrives. */
async function streamChat(
  message: string,
  sessionId: string | null,
  onEvent: (e: ChatStreamEvent) => void,
  signal?: AbortSignal,
): Promise<void> {
  let res: Response;
  try {
    res = await fetch("/api/chat/stream", {
      method: "POST",
      headers: { "Content-Type": "application/json" },
      body: JSON.stringify({ message, session_id: sessionId }),
      signal,
    });
  } catch (e) {
    if ((e as Error).name === "AbortError") throw e;
    throw new ApiError("Can't reach the API. Check that retail-ops-api is running.", 0, null);
  }
  if (!res.ok || !res.body) throw await errorFrom(res);

  const reader = res.body.pipeThrough(new TextDecoderStream()).getReader();
  let buffer = "";
  for (;;) {
    const { value, done } = await reader.read();
    if (done) break;
    buffer += value;
    let boundary: number;
    while ((boundary = buffer.indexOf("\n\n")) !== -1) {
      const block = buffer.slice(0, boundary);
      buffer = buffer.slice(boundary + 2);
      let event = "message";
      let data = "";
      for (const line of block.split("\n")) {
        if (line.startsWith("event: ")) event = line.slice(7);
        else if (line.startsWith("data: ")) data += line.slice(6);
      }
      if (data) onEvent({ event, data: JSON.parse(data) } as ChatStreamEvent);
    }
  }
}

async function uploadInvoice(file: File): Promise<InvoiceDetail> {
  const form = new FormData();
  form.append("file", file);
  let res: Response;
  try {
    res = await fetch("/api/invoices", { method: "POST", body: form }); // browser sets the multipart header
  } catch {
    throw new ApiError("Can't reach the API. Check that retail-ops-api is running.", 0, null);
  }
  if (!res.ok) throw await errorFrom(res);
  return res.json();
}

export interface LineUpdate {
  product_id?: number;
  clear_product?: boolean;
  ignored?: boolean;
  quantity?: number;
}

export const api = {
  health: () => request<Health>("/api/health"),
  invoices: (status?: InvoiceStatus) =>
    request<{ counts: Partial<Record<InvoiceStatus, number>>; invoices: InvoiceSummary[] }>(
      `/api/invoices${status ? `?status=${status}` : ""}`,
    ),
  invoice: (id: number) => request<InvoiceDetail>(`/api/invoices/${id}`),
  invoiceFileUrl: (id: number) => `/api/invoices/${id}/file`,
  uploadInvoice,
  updateLine: (invoiceId: number, lineId: number, body: LineUpdate) =>
    request<InvoiceDetail>(`/api/invoices/${invoiceId}/lines/${lineId}`, {
      method: "PATCH",
      body: JSON.stringify(body),
    }),
  approveInvoice: (id: number, note?: string) =>
    request<InvoiceDetail>(`/api/invoices/${id}/approve`, { method: "POST", body: JSON.stringify({ note }) }),
  rejectInvoice: (id: number, note?: string) =>
    request<InvoiceDetail>(`/api/invoices/${id}/reject`, { method: "POST", body: JSON.stringify({ note }) }),
  products: (q: string) => request<ProductHit[]>(`/api/products?q=${encodeURIComponent(q)}&limit=12`),
  overview: () => request<Overview>("/api/overview"),
  tools: () => request<ToolInfo[]>("/api/tools"),
  callTool: (name: string, args: Record<string, unknown>) =>
    request<ToolCallResult>(`/api/tools/${encodeURIComponent(name)}`, {
      method: "POST",
      body: JSON.stringify({ arguments: args }),
    }),
  prompt: (name: string) => request<{ name: string; text: string }>(`/api/prompts/${encodeURIComponent(name)}`),
  getChat: (sessionId: string) => request<SessionOut>(`/api/chat/${encodeURIComponent(sessionId)}`),
  resetChat: (sessionId: string) =>
    request<void>(`/api/chat/${encodeURIComponent(sessionId)}`, { method: "DELETE" }),
  streamChat,
};
