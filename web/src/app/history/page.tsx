"use client";

import { useState } from "react";
import { useQuery } from "@tanstack/react-query";
import { api } from "@/lib/api";
import { Card, CardContent } from "@/components/ui/card";
import { Badge } from "@/components/ui/badge";
import { Button } from "@/components/ui/button";
import { Input } from "@/components/ui/input";
import { Skeleton } from "@/components/ui/skeleton";
import { formatDateTime } from "@/lib/utils";
import type { EventOut } from "@/lib/types";

const PAGE_SIZE = 25;

export default function HistoryPage() {
  const today = new Date().toISOString().slice(0, 10);
  const [date, setDate] = useState(today);
  const [type, setType] = useState("");
  const [page, setPage] = useState(0);
  const [expanded, setExpanded] = useState<string | null>(null);

  const { data, isLoading } = useQuery({
    queryKey: ["events", { date, type, page }],
    queryFn: () =>
      api.events({
        date,
        type: type || undefined,
        limit: PAGE_SIZE,
        offset: page * PAGE_SIZE,
      }),
  });

  const totalPages = data ? Math.max(1, Math.ceil(data.total / PAGE_SIZE)) : 1;

  return (
    <div className="space-y-6">
      <header>
        <h1 className="text-2xl font-bold tracking-tight">History</h1>
        <p className="text-sm text-muted-foreground">Browse past events with filters</p>
      </header>

      <div className="flex flex-wrap items-end gap-3">
        <div>
          <label className="mb-1 block text-xs text-muted-foreground">Date</label>
          <Input
            type="date"
            value={date}
            onChange={(e) => {
              setDate(e.target.value);
              setPage(0);
            }}
          />
        </div>
        <div>
          <label className="mb-1 block text-xs text-muted-foreground">Type</label>
          <Input
            placeholder="all"
            value={type}
            onChange={(e) => {
              setType(e.target.value);
              setPage(0);
            }}
          />
        </div>
      </div>

      <Card>
        <CardContent className="space-y-2 p-4">
          {isLoading ? (
            [0, 1, 2, 3, 4].map((i) => <Skeleton key={i} className="h-14 w-full" />)
          ) : !data || data.items.length === 0 ? (
            <p className="py-8 text-center text-sm text-muted-foreground">No events found</p>
          ) : (
            data.items.map((ev) => {
              const hasSnapshot = Boolean(ev.metadata?.has_snapshot);
              const isOpen = expanded === ev.id;
              return (
                <div key={ev.id} className="rounded-md border border-border/50 bg-background/50">
                  <button
                    type="button"
                    className="flex w-full items-center justify-between p-3 text-left"
                    onClick={() => setExpanded(isOpen ? null : ev.id)}
                  >
                    <div className="flex items-center gap-3">
                      <Badge>{ev.event_type}</Badge>
                      <div>
                        <div className="text-sm">{ev.description ?? "—"}</div>
                        <div className="text-xs text-muted-foreground">
                          {formatDateTime(ev.timestamp)}
                        </div>
                      </div>
                    </div>
                    <div className="flex items-center gap-2">
                      {ev.confidence !== null && (
                        <span className="text-xs text-muted-foreground">
                          {Math.round(ev.confidence * 100)}%
                        </span>
                      )}
                      {hasSnapshot && (
                        <span className="text-xs text-muted-foreground">
                          {isOpen ? "▲" : "▼"}
                        </span>
                      )}
                    </div>
                  </button>
                  {isOpen && hasSnapshot && (
                    <div className="border-t border-border/50 p-3">
                      {/* eslint-disable-next-line @next/next/no-img-element */}
                      <img
                        src={api.eventSnapshot(ev.id)}
                        alt={`Snapshot for ${ev.event_type} event`}
                        className="max-h-80 rounded-md object-contain"
                      />
                    </div>
                  )}
                </div>
              );
            })
          )}
        </CardContent>
      </Card>

      <div className="flex items-center justify-between">
        <Button
          variant="outline"
          disabled={page === 0}
          onClick={() => setPage((p) => Math.max(0, p - 1))}
        >
          Previous
        </Button>
        <span className="text-sm text-muted-foreground">
          Page {page + 1} of {totalPages} · {data?.total ?? 0} events
        </span>
        <Button
          variant="outline"
          disabled={page + 1 >= totalPages}
          onClick={() => setPage((p) => p + 1)}
        >
          Next
        </Button>
      </div>
    </div>
  );
}
