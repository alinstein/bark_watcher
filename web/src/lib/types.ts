export interface EventOut {
  id: string;
  timestamp: string;
  event_type: string;
  description: string | null;
  confidence: number | null;
  duration_seconds: number | null;
  thumbnail_path: string | null;
  video_path: string | null;
  metadata: Record<string, unknown>;
}

export interface PaginatedEvents {
  items: EventOut[];
  total: number;
  limit: number;
  offset: number;
}

export interface CameraOut {
  name: string;
  events_today: number;
  snapshot_url: string;
}

export interface AlertOut {
  id: string;
  timestamp: string;
  alert_type: string;
  priority: "info" | "warning" | "critical";
  message: string;
  event_id: string | null;
  acknowledged: boolean;
}

export interface StatBucket {
  date: string;
  event_type: string;
  count: number;
}

export interface DailySummaryOut {
  date: string;
  activity_score: number;
  summary: string | null;
  metadata: Record<string, unknown>;
}

export interface HealthResponse {
  status: "ok" | "degraded";
  services: { database: boolean; frigate: boolean; llm: boolean };
  auth_enabled: boolean;
}

export interface ChatResponse {
  response: string;
  thread_id: string;
}

export type WSMessage =
  | { type: "hello"; data: { clients: number } }
  | { type: "event.frigate"; data: Record<string, unknown> }
  | { type: string; data: unknown };
