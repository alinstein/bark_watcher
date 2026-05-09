"use client";

import { useCallback, useEffect, useRef, useState } from "react";
import { useQuery } from "@tanstack/react-query";
import { api } from "@/lib/api";
import { Card } from "@/components/ui/card";
import { Badge } from "@/components/ui/badge";
import { Skeleton } from "@/components/ui/skeleton";
import { formatTime } from "@/lib/utils";

const SNAPSHOT_INTERVAL = 2000; // 2s — balances freshness vs network load

export function CameraGrid() {
  const { data: cameras, isLoading } = useQuery({
    queryKey: ["cameras"],
    queryFn: api.cameras,
    refetchInterval: 30_000,
  });
  const [tick, setTick] = useState(() => Date.now());

  useEffect(() => {
    const id = setInterval(() => setTick(Date.now()), SNAPSHOT_INTERVAL);
    return () => clearInterval(id);
  }, []);

  if (isLoading) {
    return (
      <div className="grid gap-4 md:grid-cols-2 xl:grid-cols-3">
        {[0, 1, 2].map((i) => (
          <Skeleton key={i} className="aspect-video w-full" />
        ))}
      </div>
    );
  }

  if (!cameras || cameras.length === 0) {
    return (
      <Card className="p-8 text-center text-muted-foreground">No cameras configured</Card>
    );
  }

  return (
    <div className="grid gap-4 md:grid-cols-2 xl:grid-cols-3">
      {cameras.map((cam) => (
        <Card key={cam.name} className="overflow-hidden">
          <div className="relative aspect-video bg-black">
            {/* eslint-disable-next-line @next/next/no-img-element */}
            <img
              src={api.cameraSnapshot(cam.name, tick)}
              alt={cam.name}
              className="h-full w-full object-cover"
              loading="eager"
            />
            <div className="absolute left-3 top-3 flex items-center gap-2 rounded-md bg-black/60 px-2 py-1 text-xs text-white backdrop-blur">
              <span className="h-2 w-2 animate-pulse rounded-full bg-red-500" />
              LIVE · {formatTime(new Date(tick))}
            </div>
            <Badge className="absolute right-3 top-3 bg-black/60 text-white backdrop-blur">
              {cam.events_today} today
            </Badge>
          </div>
          <div className="p-3 text-sm font-medium capitalize">{cam.name}</div>
        </Card>
      ))}
    </div>
  );
}
