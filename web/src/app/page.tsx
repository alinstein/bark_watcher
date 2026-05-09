"use client";

import { CameraGrid } from "@/components/camera/CameraGrid";
import { EventTimeline } from "@/components/events/EventTimeline";
import { HealthBanner } from "@/components/shell/HealthBanner";
import { useLiveEvents } from "@/hooks/useLiveEvents";

export default function LiveViewPage() {
  useLiveEvents();
  return (
    <div className="space-y-6">
      <HealthBanner />
      <header>
        <h1 className="text-2xl font-bold tracking-tight">Live View</h1>
        <p className="text-sm text-muted-foreground">Real-time camera feeds and recent activity</p>
      </header>
      <CameraGrid />
      <EventTimeline />
    </div>
  );
}
