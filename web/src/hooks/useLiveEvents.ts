"use client";

import { useEffect } from "react";
import { useQueryClient } from "@tanstack/react-query";
import { ReconnectingWS } from "@/lib/ws";
import type { WSMessage } from "@/lib/types";

export function useLiveEvents() {
  const qc = useQueryClient();

  useEffect(() => {
    const proto = window.location.protocol === "https:" ? "wss:" : "ws:";
    const url = `${proto}//${window.location.host}/api/v1/ws/events`;
    const ws = new ReconnectingWS(url, (msg) => {
      if (msg.type === "event.frigate" || msg.type.startsWith("event.")) {
        qc.invalidateQueries({ queryKey: ["events"] });
        qc.invalidateQueries({ queryKey: ["events", "recent"] });
        qc.invalidateQueries({ queryKey: ["cameras"] });
      }
      if (msg.type.startsWith("alert.")) {
        qc.invalidateQueries({ queryKey: ["alerts"] });
      }
    });
    ws.connect();
    return () => ws.close();
  }, [qc]);
}
