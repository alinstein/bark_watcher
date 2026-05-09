import type { WSMessage } from "./types";

export function wsUrl(): string {
  if (typeof window === "undefined") return "";
  const proto = window.location.protocol === "https:" ? "wss:" : "ws:";
  const token = process.env.NEXT_PUBLIC_API_TOKEN || "";
  const tokenParam = token ? `?token=${encodeURIComponent(token)}` : "";
  return `${proto}//${window.location.host}/api/v1/ws/events${tokenParam}`;
}

export class ReconnectingWS {
  private ws: WebSocket | null = null;
  private closed = false;
  private retry = 0;

  constructor(
    private url: string,
    private onMessage: (msg: WSMessage) => void,
    private onStateChange?: (open: boolean) => void
  ) {}

  connect() {
    if (this.closed) return;
    try {
      this.ws = new WebSocket(this.url);
      this.ws.onopen = () => {
        this.retry = 0;
        this.onStateChange?.(true);
      };
      this.ws.onmessage = (ev) => {
        try {
          this.onMessage(JSON.parse(ev.data));
        } catch {
          /* ignore non-JSON */
        }
      };
      this.ws.onclose = () => {
        this.onStateChange?.(false);
        if (!this.closed) this.scheduleReconnect();
      };
      this.ws.onerror = () => this.ws?.close();
    } catch {
      this.scheduleReconnect();
    }
  }

  private scheduleReconnect() {
    const delay = Math.min(30000, 1000 * 2 ** this.retry++);
    setTimeout(() => this.connect(), delay);
  }

  close() {
    this.closed = true;
    this.ws?.close();
  }
}
