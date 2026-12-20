import type {
  ChatStreamEvent,
  Health,
  Overview,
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

export const api = {
  health: () => request<Health>("/api/health"),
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
