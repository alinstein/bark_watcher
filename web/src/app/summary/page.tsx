"use client";

import { useState } from "react";
import { useMutation, useQuery, useQueryClient } from "@tanstack/react-query";
import { api } from "@/lib/api";
import { Card, CardContent, CardHeader, CardTitle } from "@/components/ui/card";
import { Button } from "@/components/ui/button";
import { Skeleton } from "@/components/ui/skeleton";
import { Badge } from "@/components/ui/badge";

export default function SummaryPage() {
  const qc = useQueryClient();
  const [busy, setBusy] = useState(false);
  const { data, isLoading } = useQuery({
    queryKey: ["summaries", 14],
    queryFn: () => api.summaries(14),
  });

  const generate = useMutation({
    mutationFn: () => api.generateSummary(),
    onMutate: () => setBusy(true),
    onSettled: () => setBusy(false),
    onSuccess: () => qc.invalidateQueries({ queryKey: ["summaries"] }),
  });

  return (
    <div className="space-y-6">
      <header className="flex items-center justify-between">
        <div>
          <h1 className="text-2xl font-bold tracking-tight">Daily Summary</h1>
          <p className="text-sm text-muted-foreground">VLM-generated daily activity recaps</p>
        </div>
        <Button onClick={() => generate.mutate()} disabled={busy}>
          {busy ? "Generating…" : "Generate today"}
        </Button>
      </header>

      {isLoading ? (
        <div className="space-y-3">
          {[0, 1, 2].map((i) => (
            <Skeleton key={i} className="h-32 w-full" />
          ))}
        </div>
      ) : !data || data.length === 0 ? (
        <Card className="p-8 text-center text-muted-foreground">No summaries yet</Card>
      ) : (
        data.map((s) => (
          <Card key={s.date}>
            <CardHeader className="flex flex-row items-center justify-between">
              <CardTitle>{s.date}</CardTitle>
              <Badge variant="secondary">activity {s.activity_score.toFixed(1)}</Badge>
            </CardHeader>
            <CardContent>
              <p className="whitespace-pre-wrap text-sm leading-relaxed text-foreground/90">
                {s.summary ?? "No summary text"}
              </p>
            </CardContent>
          </Card>
        ))
      )}
    </div>
  );
}
