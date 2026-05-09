import type {
  AlertOut,
  CameraOut,
  ChatResponse,
  DailySummaryOut,
  EventOut,
  HealthResponse,
  PaginatedEvents,
  StatBucket,
} from "./types";

const BASE = "/api/v1";

function authHeaders(): HeadersInit {
  // Token is exposed via NEXT_PUBLIC_API_TOKEN only for local single-user setups.
  // In production, the rewrite proxy in next.config.mjs should add the header server-side.
  const token =
    typeof window === "undefined"
      ? process.env.BARKWATCHER_API_TOKEN || ""
      : process.env.NEXT_PUBLIC_API_TOKEN || "";
  return token ? { Authorization: `Bearer ${token}` } : {};
}

async function jsonFetch<T>(path: string, init?: RequestInit): Promise<T> {
  const res = await fetch(`${BASE}${path}`, {
    ...init,
    headers: {
      "Content-Type": "application/json",
      ...authHeaders(),
      ...(init?.headers || {}),
    },
    cache: "no-store",
  });
  if (!res.ok) {
    const text = await res.text().catch(() => "");
    throw new Error(`API ${res.status}: ${text || res.statusText}`);
  }
  if (res.status === 204) return undefined as T;
  return res.json() as Promise<T>;
}

export const api = {
  health: () => jsonFetch<HealthResponse>("/health"),

  cameras: () => jsonFetch<CameraOut[]>("/cameras"),
  cameraSnapshot: (name: string, ts: number) =>
    `${BASE}/cameras/${encodeURIComponent(name)}/snapshot?t=${ts}`,

  events: (params: { date?: string; type?: string; limit?: number; offset?: number }) => {
    const q = new URLSearchParams();
    if (params.date) q.set("date", params.date);
    if (params.type) q.set("type", params.type);
    if (params.limit !== undefined) q.set("limit", String(params.limit));
    if (params.offset !== undefined) q.set("offset", String(params.offset));
    return jsonFetch<PaginatedEvents>(`/events?${q.toString()}`);
  },
  recentEvents: (limit = 20) => jsonFetch<EventOut[]>(`/events/recent?limit=${limit}`),
  event: (id: string) => jsonFetch<EventOut>(`/events/${id}`),
  eventSnapshot: (id: string) => `${BASE}/events/${encodeURIComponent(id)}/snapshot`,

  recentAlerts: (limit = 20) => jsonFetch<AlertOut[]>(`/alerts/recent?limit=${limit}`),
  acknowledgeAlert: (id: string) =>
    jsonFetch<void>(`/alerts/${id}/acknowledge`, { method: "POST" }),

  stats: (days = 7) => jsonFetch<StatBucket[]>(`/analytics/stats?days=${days}`),

  summaries: (days = 14) => jsonFetch<DailySummaryOut[]>(`/summaries?days=${days}`),
  summary: (date: string) => jsonFetch<DailySummaryOut>(`/summaries/${date}`),
  generateSummary: (date?: string) =>
    jsonFetch<{ status: string; date: string }>(
      `/summaries/generate${date ? `?target_date=${date}` : ""}`,
      { method: "POST" }
    ),

  chat: (message: string, thread_id = "default") =>
    jsonFetch<ChatResponse>("/chat", {
      method: "POST",
      body: JSON.stringify({ message, thread_id }),
    }),

  chatHistory: (thread_id = "default") =>
    jsonFetch<{ role: string; content: string }[]>(`/chat/history?thread_id=${thread_id}`),

  listThreads: () =>
    jsonFetch<{ thread_id: string; checkpoint_count: number }[]>(`/chat/threads`),

  deleteThread: (thread_id: string) =>
    jsonFetch<void>(`/chat/threads/${encodeURIComponent(thread_id)}`, { method: "DELETE" }),
};

export function chatStreamUrl(q: string, threadId = "default"): string {
  const params = new URLSearchParams({ q, thread_id: threadId });
  return `${BASE}/chat/stream?${params.toString()}`;
}
