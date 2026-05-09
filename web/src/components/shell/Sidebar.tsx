"use client";

import Link from "next/link";
import { usePathname } from "next/navigation";
import { Activity, AlertTriangle, BarChart3, Calendar, Clock, MessageCircle, Video } from "lucide-react";
import { cn } from "@/lib/utils";

const NAV = [
  { href: "/", label: "Live View", icon: Video },
  { href: "/history", label: "History", icon: Clock },
  { href: "/alerts", label: "Alerts", icon: AlertTriangle },
  { href: "/analytics", label: "Analytics", icon: BarChart3 },
  { href: "/summary", label: "Daily Summary", icon: Calendar },
  { href: "/chat", label: "Chat", icon: MessageCircle },
];

export function Sidebar() {
  const pathname = usePathname();
  return (
    <aside className="hidden md:flex md:w-60 md:flex-col md:gap-1 md:border-r md:border-border md:p-4">
      <div className="mb-6 flex items-center gap-2 px-2">
        <Activity className="h-6 w-6 text-primary" />
        <span className="text-lg font-bold tracking-tight">BarkWatcher</span>
      </div>
      <nav className="flex flex-col gap-1">
        {NAV.map(({ href, label, icon: Icon }) => {
          const active = pathname === href;
          return (
            <Link
              key={href}
              href={href}
              className={cn(
                "flex items-center gap-3 rounded-md px-3 py-2 text-sm transition-colors",
                active
                  ? "bg-primary/15 text-primary"
                  : "text-muted-foreground hover:bg-accent hover:text-foreground"
              )}
            >
              <Icon className="h-4 w-4" />
              {label}
            </Link>
          );
        })}
      </nav>
    </aside>
  );
}
