"use client";

import { useQuery } from "@tanstack/react-query";
import { api } from "@/lib/api";
import { Card, CardContent, CardHeader, CardTitle } from "@/components/ui/card";
import { Badge } from "@/components/ui/badge";
import { Skeleton } from "@/components/ui/skeleton";
import { formatTime } from "@/lib/utils";

const TYPE_VARIANT: Record<string, "default" | "secondary" | "warning" | "destructive" | "success"> = {
  bark: "warning",
  whine: "warning",
  potty: "destructive",
  play: "success",
  sleep: "secondary",
};

export function EventTimeline({ limit = 10 }: { limit?: number }) {
  const { data, isLoading } = useQuery({
    queryKey: ["events", "recent", limit],
    queryFn: () => api.recentEvents(limit),
    refetchInterval: 30_000,
  });

  return (
    <Card>
      <CardHeader>
        <CardTitle>Recent activity</CardTitle>
      </CardHeader>
      <CardContent className="space-y-2">
        {isLoading
          ? [0, 1, 2, 3].map((i) => <Skeleton key={i} className="h-12 w-full" />)
          : !data || data.length === 0
          ? <p className="text-sm text-muted-foreground">No events yet</p>
          : data.map((ev) => (
              <div
                key={ev.id}
                className="flex items-center justify-between rounded-md border border-border/50 bg-background/50 p-3"
              >
                <div className="flex items-center gap-3">
                  <Badge variant={TYPE_VARIANT[ev.event_type] ?? "default"}>{ev.event_type}</Badge>
                  <span className="text-sm text-foreground">{ev.description ?? "—"}</span>
                </div>
                <span className="text-xs text-muted-foreground">{formatTime(ev.timestamp)}</span>
              </div>
            ))}
      </CardContent>
    </Card>
  );
}
