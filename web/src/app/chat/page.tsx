"use client";

import { Suspense, useCallback, useEffect, useRef, useState } from "react";
import { useRouter, useSearchParams } from "next/navigation";
import { Plus, Send, Trash2 } from "lucide-react";
import { Card, CardContent } from "@/components/ui/card";
import { Button } from "@/components/ui/button";
import { Input } from "@/components/ui/input";
import { Skeleton } from "@/components/ui/skeleton";
import { api, chatStreamUrl } from "@/lib/api";
import { cn } from "@/lib/utils";

interface Message {
  role: "user" | "assistant";
  content: string;
}

interface ThreadInfo {
  thread_id: string;
  checkpoint_count: number;
}

function newThreadId(): string {
  const d = new Date();
  const pad = (n: number) => String(n).padStart(2, "0");
  return `${d.getFullYear()}-${pad(d.getMonth() + 1)}-${pad(d.getDate())}-${pad(d.getHours())}${pad(d.getMinutes())}`;
}

export default function ChatPage() {
  return (
    <Suspense fallback={<div className="p-4 text-sm text-muted-foreground">Loading…</div>}>
      <ChatPageInner />
    </Suspense>
  );
}

function ChatPageInner() {
  const router = useRouter();
  const searchParams = useSearchParams();
  const threadId = searchParams.get("thread") ?? "default";

  const [threads, setThreads] = useState<ThreadInfo[]>([]);
  const [messages, setMessages] = useState<Message[]>([]);
  const [input, setInput] = useState("");
  const [streaming, setStreaming] = useState(false);
  const [loadingHistory, setLoadingHistory] = useState(true);
  const scrollRef = useRef<HTMLDivElement>(null);
  const esRef = useRef<EventSource | null>(null);

  const refreshThreads = useCallback(() => {
    api.listThreads().then(setThreads).catch(() => setThreads([]));
  }, []);

  useEffect(() => {
    refreshThreads();
  }, [refreshThreads]);

  useEffect(() => {
    setLoadingHistory(true);
    setMessages([]);
    api.chatHistory(threadId).then((history) => {
      setMessages(history as Message[]);
    }).catch(() => {
      // history unavailable — start fresh
    }).finally(() => setLoadingHistory(false));
  }, [threadId]);

  useEffect(() => {
    scrollRef.current?.scrollTo({ top: scrollRef.current.scrollHeight, behavior: "smooth" });
  }, [messages]);

  useEffect(() => () => esRef.current?.close(), []);

  function selectThread(id: string) {
    if (id === threadId) return;
    router.push(`/chat?thread=${encodeURIComponent(id)}`);
  }

  function newChat() {
    router.push(`/chat?thread=${encodeURIComponent(newThreadId())}`);
  }

  async function deleteThread(id: string, e: React.MouseEvent) {
    e.stopPropagation();
    try {
      await api.deleteThread(id);
    } catch {
      alert("Failed to delete thread.");
      return;
    }
    refreshThreads();
    if (id === threadId) {
      // We just deleted the open thread — go to a fresh one.
      router.push(`/chat?thread=${encodeURIComponent(newThreadId())}`);
    }
  }

  function send() {
    const q = input.trim();
    if (!q || streaming) return;
    setMessages((m) => [...m, { role: "user", content: q }, { role: "assistant", content: "" }]);
    setInput("");
    setStreaming(true);

    const es = new EventSource(chatStreamUrl(q, threadId));
    esRef.current = es;

    es.onmessage = (ev) => {
      try {
        const data = JSON.parse(ev.data);
        if (data.delta) {
          setMessages((m) => {
            const copy = [...m];
            copy[copy.length - 1] = {
              role: "assistant",
              content: copy[copy.length - 1].content + data.delta,
            };
            return copy;
          });
        }
        if (data.done) {
          es.close();
          setStreaming(false);
          refreshThreads();  // surface the new/updated thread in the sidebar
        }
        if (data.error) {
          setMessages((m) => {
            const copy = [...m];
            copy[copy.length - 1] = { role: "assistant", content: `Error: ${data.error}` };
            return copy;
          });
          es.close();
          setStreaming(false);
        }
      } catch {
        /* ignore */
      }
    };
    es.onerror = () => {
      es.close();
      setStreaming(false);
    };
  }

  return (
    <div className="flex h-[calc(100vh-4rem)] gap-4">
      {/* Sidebar */}
      <aside className="flex w-64 shrink-0 flex-col gap-2">
        <Button onClick={newChat} variant="default" className="w-full justify-start gap-2">
          <Plus className="h-4 w-4" />
          New Chat
        </Button>
        <Card className="flex-1 overflow-hidden">
          <CardContent className="h-full overflow-y-auto p-2">
            {threads.length === 0 ? (
              <p className="px-2 py-4 text-xs text-muted-foreground">No chats yet.</p>
            ) : (
              <ul className="space-y-1">
                {threads.map((t) => (
                  <li key={t.thread_id}>
                    <button
                      onClick={() => selectThread(t.thread_id)}
                      className={cn(
                        "group flex w-full items-center justify-between rounded-md px-2 py-1.5 text-left text-sm",
                        t.thread_id === threadId
                          ? "bg-primary/10 text-foreground"
                          : "hover:bg-muted text-muted-foreground"
                      )}
                    >
                      <span className="truncate" title={t.thread_id}>{t.thread_id}</span>
                      <Trash2
                        onClick={(e) => deleteThread(t.thread_id, e)}
                        className="h-3.5 w-3.5 shrink-0 opacity-0 transition-opacity hover:text-destructive group-hover:opacity-100"
                      />
                    </button>
                  </li>
                ))}
              </ul>
            )}
          </CardContent>
        </Card>
      </aside>

      {/* Main chat */}
      <div className="flex flex-1 flex-col gap-4">
        <header>
          <h1 className="text-2xl font-bold tracking-tight">Chat</h1>
          <p className="text-sm text-muted-foreground">
            Thread: <span className="font-mono text-xs">{threadId}</span>
          </p>
        </header>

        <Card className="flex-1 overflow-hidden">
          <CardContent className="h-full overflow-y-auto p-4" ref={scrollRef}>
            {loadingHistory ? (
              <div className="space-y-3">
                {[0, 1, 2].map((i) => <Skeleton key={i} className="h-10 w-3/4" />)}
              </div>
            ) : messages.length === 0 ? (
              <div className="flex h-full items-center justify-center text-sm text-muted-foreground">
                Try “What did my puppy do today?” or “Any whining this week?”
              </div>
            ) : (
              <div className="space-y-3">
                {messages.map((m, i) => (
                  <div
                    key={i}
                    className={cn("flex", m.role === "user" ? "justify-end" : "justify-start")}
                  >
                    <div
                      className={cn(
                        "max-w-[80%] whitespace-pre-wrap rounded-2xl px-4 py-2 text-sm",
                        m.role === "user"
                          ? "bg-primary text-primary-foreground"
                          : "bg-muted text-foreground"
                      )}
                    >
                      {m.content || (streaming && i === messages.length - 1 ? "…" : "")}
                    </div>
                  </div>
                ))}
              </div>
            )}
          </CardContent>
        </Card>

        <form
          className="flex gap-2"
          onSubmit={(e) => {
            e.preventDefault();
            send();
          }}
        >
          <Input
            value={input}
            onChange={(e) => setInput(e.target.value)}
            placeholder="Ask anything…"
            disabled={streaming || loadingHistory}
          />
          <Button type="submit" disabled={streaming || loadingHistory || !input.trim()}>
            <Send className="h-4 w-4" />
          </Button>
        </form>
      </div>
    </div>
  );
}
