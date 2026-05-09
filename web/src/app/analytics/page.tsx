"use client";

import { useMemo, useState } from "react";
import { useQuery } from "@tanstack/react-query";
import {
  Bar,
  BarChart,
  CartesianGrid,
  Cell,
  Legend,
  Pie,
  PieChart,
  ResponsiveContainer,
  Tooltip,
  XAxis,
  YAxis,
} from "recharts";
import { api } from "@/lib/api";
import { Card, CardContent, CardHeader, CardTitle } from "@/components/ui/card";
import { Button } from "@/components/ui/button";
import { Skeleton } from "@/components/ui/skeleton";

const COLORS = ["#7c3aed", "#06b6d4", "#f59e0b", "#ef4444", "#10b981", "#ec4899"];

export default function AnalyticsPage() {
  const [days, setDays] = useState(7);
  const { data, isLoading } = useQuery({
    queryKey: ["analytics", days],
    queryFn: () => api.stats(days),
  });

  const { byDay, byType } = useMemo(() => {
    if (!data) return { byDay: [], byType: [] };
    const dayMap = new Map<string, Record<string, number | string>>();
    const typeMap = new Map<string, number>();
    for (const row of data) {
      const day = dayMap.get(row.date) ?? { date: row.date };
      day[row.event_type] = (day[row.event_type] as number | undefined) ?? 0;
      day[row.event_type] = (day[row.event_type] as number) + row.count;
      dayMap.set(row.date, day);
      typeMap.set(row.event_type, (typeMap.get(row.event_type) ?? 0) + row.count);
    }
    return {
      byDay: Array.from(dayMap.values()).sort((a, b) =>
        String(a.date).localeCompare(String(b.date))
      ),
      byType: Array.from(typeMap.entries()).map(([name, value]) => ({ name, value })),
    };
  }, [data]);

  const allTypes = Array.from(new Set(byType.map((t) => t.name)));

  return (
    <div className="space-y-6">
      <header className="flex items-center justify-between">
        <div>
          <h1 className="text-2xl font-bold tracking-tight">Analytics</h1>
          <p className="text-sm text-muted-foreground">Activity trends over time</p>
        </div>
        <div className="flex gap-2">
          {[7, 14, 30].map((d) => (
            <Button
              key={d}
              variant={days === d ? "default" : "outline"}
              size="sm"
              onClick={() => setDays(d)}
            >
              {d}d
            </Button>
          ))}
        </div>
      </header>

      <div className="grid gap-4 md:grid-cols-2">
        <Card>
          <CardHeader>
            <CardTitle>Events by day</CardTitle>
          </CardHeader>
          <CardContent className="h-72">
            {isLoading ? (
              <Skeleton className="h-full w-full" />
            ) : (
              <ResponsiveContainer width="100%" height="100%">
                <BarChart data={byDay}>
                  <CartesianGrid stroke="#1f2937" strokeDasharray="3 3" />
                  <XAxis dataKey="date" stroke="#9ca3af" fontSize={11} />
                  <YAxis stroke="#9ca3af" fontSize={11} />
                  <Tooltip contentStyle={{ background: "#0b0e1a", border: "1px solid #1f2937" }} />
                  <Legend />
                  {allTypes.map((t, i) => (
                    <Bar key={t} dataKey={t} stackId="a" fill={COLORS[i % COLORS.length]} />
                  ))}
                </BarChart>
              </ResponsiveContainer>
            )}
          </CardContent>
        </Card>

        <Card>
          <CardHeader>
            <CardTitle>Distribution by type</CardTitle>
          </CardHeader>
          <CardContent className="h-72">
            {isLoading ? (
              <Skeleton className="h-full w-full" />
            ) : (
              <ResponsiveContainer width="100%" height="100%">
                <PieChart>
                  <Pie data={byType} dataKey="value" nameKey="name" outerRadius={90} label>
                    {byType.map((_, i) => (
                      <Cell key={i} fill={COLORS[i % COLORS.length]} />
                    ))}
                  </Pie>
                  <Tooltip contentStyle={{ background: "#0b0e1a", border: "1px solid #1f2937" }} />
                </PieChart>
              </ResponsiveContainer>
            )}
          </CardContent>
        </Card>
      </div>
    </div>
  );
}
