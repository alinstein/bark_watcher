"use client";

import { useMutation, useQuery, useQueryClient } from "@tanstack/react-query";
import { api } from "@/lib/api";
import { Card, CardContent, CardHeader, CardTitle } from "@/components/ui/card";
import { Badge } from "@/components/ui/badge";
import { Button } from "@/components/ui/button";
import { Skeleton } from "@/components/ui/skeleton";
import { formatDateTime } from "@/lib/utils";
import { useLiveEvents } from "@/hooks/useLiveEvents";

const PRIORITY_VARIANT: Record<string, "default" | "warning" | "destructive"> = {
  info: "default",
  warning: "warning",
  critical: "destructive",
};

export default function AlertsPage() {
  useLiveEvents();
  const qc = useQueryClient();
  const { data, isLoading } = useQuery({
    queryKey: ["alerts"],
    queryFn: () => api.recentAlerts(50),
    refetchInterval: 30_000,
  });

  const ack = useMutation({
    mutationFn: (id: string) => api.acknowledgeAlert(id),
    onSuccess: () => qc.invalidateQueries({ queryKey: ["alerts"] }),
  });

  const active = data?.filter((a) => !a.acknowledged) ?? [];
  const acknowledged = data?.filter((a) => a.acknowledged) ?? [];

  return (
    <div className="space-y-6">
      <header>
        <h1 className="text-2xl font-bold tracking-tight">Alerts</h1>
        <p className="text-sm text-muted-foreground">
          Behavioral alerts from the monitoring pipeline
        </p>
      </header>

      <Card>
        <CardHeader>
          <CardTitle>
            Active alerts{" "}
            {active.length > 0 && (
              <Badge variant="destructive" className="ml-2">
                {active.length}
              </Badge>
            )}
          </CardTitle>
        </CardHeader>
        <CardContent className="space-y-2">
          {isLoading ? (
            [0, 1, 2].map((i) => <Skeleton key={i} className="h-16 w-full" />)
          ) : active.length === 0 ? (
            <p className="py-4 text-center text-sm text-muted-foreground">
              No active alerts — all clear
            </p>
          ) : (
            active.map((alert) => (
              <div
                key={alert.id}
                className="flex items-start justify-between gap-3 rounded-md border border-border/50 bg-background/50 p-3"
              >
                <div className="flex items-start gap-3">
                  <Badge variant={PRIORITY_VARIANT[alert.priority] ?? "default"}>
                    {alert.priority}
                  </Badge>
                  <div>
                    <div className="text-sm font-medium">{alert.alert_type}</div>
                    <div className="text-sm text-foreground/80">{alert.message}</div>
                    <div className="mt-1 text-xs text-muted-foreground">
                      {formatDateTime(alert.timestamp)}
                    </div>
                  </div>
                </div>
                <Button
                  variant="outline"
                  size="sm"
                  onClick={() => ack.mutate(alert.id)}
                  disabled={ack.isPending}
                >
                  Acknowledge
                </Button>
              </div>
            ))
          )}
        </CardContent>
      </Card>

      {acknowledged.length > 0 && (
        <Card>
          <CardHeader>
            <CardTitle className="text-muted-foreground">Acknowledged</CardTitle>
          </CardHeader>
          <CardContent className="space-y-2">
            {acknowledged.map((alert) => (
              <div
                key={alert.id}
                className="flex items-start gap-3 rounded-md border border-border/30 bg-background/30 p-3 opacity-60"
              >
                <Badge variant="secondary">{alert.priority}</Badge>
                <div>
                  <div className="text-sm">{alert.alert_type}</div>
                  <div className="text-sm text-foreground/60">{alert.message}</div>
                  <div className="mt-1 text-xs text-muted-foreground">
                    {formatDateTime(alert.timestamp)}
                  </div>
                </div>
              </div>
            ))}
          </CardContent>
        </Card>
      )}
    </div>
  );
}
