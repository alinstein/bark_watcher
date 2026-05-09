"use client";

import { useQuery } from "@tanstack/react-query";
import { AlertTriangle } from "lucide-react";
import { api } from "@/lib/api";

export function HealthBanner() {
  const { data } = useQuery({
    queryKey: ["health"],
    queryFn: api.health,
    refetchInterval: 60_000,
  });

  if (!data) return null;
  const down = Object.entries(data.services)
    .filter(([, ok]) => !ok)
    .map(([k]) => k);
  if (down.length === 0) return null;

  return (
    <div className="mb-4 flex items-start gap-3 rounded-xl border border-amber-500/30 bg-amber-500/10 p-4">
      <AlertTriangle className="mt-0.5 h-5 w-5 shrink-0 text-amber-400" />
      <div>
        <div className="font-medium text-amber-200">Degraded service</div>
        <div className="text-sm text-amber-200/70">
          {down.join(", ")} {down.length === 1 ? "is" : "are"} unreachable. Some features may
          not work.
        </div>
      </div>
    </div>
  );
}
