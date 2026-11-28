"use client";

import { useCallback, useEffect, useRef, useState } from "react";
import { CheckCheck, MessageSquareText, Send } from "lucide-react";
import { KeyNotSetBanner } from "@/components/KeyNotSetBanner";
import { Card } from "@/components/ui/card";
import { api } from "@/lib/api";
import type { SimMessage, WhatsAppThread } from "@/lib/types";
import { clock, cn } from "@/lib/utils";
import { useLiveEvents } from "@/lib/ws";

export default function WhatsAppPage() {
  const [threads, setThreads] = useState<WhatsAppThread[]>([]);
  const [active, setActive] = useState<string | null>(null);
  const [messages, setMessages] = useState<SimMessage[]>([]);
  const [draft, setDraft] = useState("");
  const [sending, setSending] = useState(false);
  const bottom = useRef<HTMLDivElement>(null);

  const loadThreads = useCallback(
    () =>
      api
        .waThreads()
        .then((t) => {
          setThreads(t);
          setActive((a) => a ?? t[0]?.patient_id ?? null);
        })
        .catch(() => {}),
    [],
  );
  const loadMessages = useCallback(() => {
    if (active)
      api
        .waThread(active)
        .then(setMessages)
        .catch(() => {});
  }, [active]);

  useEffect(() => {
    loadThreads();
  }, [loadThreads]);
  useEffect(loadMessages, [loadMessages]);
  useEffect(() => bottom.current?.scrollIntoView({ behavior: "smooth" }), [messages]);
  useLiveEvents((e) => {
    if ((e.type === "whatsapp.message" || e.type === "outbox.sent") && !e.replay) {
      loadThreads();
      loadMessages();
    }
  });

  const send = async () => {
    if (!active || !draft.trim()) return;
    setSending(true);
    try {
      await api.waSend(active, draft.trim());
      setDraft("");
      loadMessages();
      loadThreads();
    } finally {
      setSending(false);
    }
  };

  const thread = threads.find((t) => t.patient_id === active);

  return (
    <div className="space-y-4">
      <div>
        <h1 className="text-xl font-semibold">WhatsApp (simulated)</h1>
        <p className="text-sm text-muted-foreground">
          Same engine as the phone call: confirmations, tokens, prep instructions, reschedules. You
          are typing as the patient.
        </p>
      </div>
      <KeyNotSetBanner keys={["WHATSAPP", "LLM"]} />
      <Card className="grid h-[620px] grid-cols-[260px_1fr] overflow-hidden">
        <aside className="overflow-y-auto border-r border-border">
          {threads.map((t) => (
            <button
              key={t.patient_id}
              onClick={() => setActive(t.patient_id)}
              className={cn(
                "block w-full border-b border-border px-3 py-2.5 text-left hover:bg-muted",
                active === t.patient_id && "bg-muted",
              )}
            >
              <div className="flex items-center justify-between">
                <span className="text-sm font-medium">{t.name_masked}</span>
                <span className="text-[11px] text-muted-foreground">
                  {t.last && clock(t.last.created_at)}
                </span>
              </div>
              <p className="font-mono text-[11px] text-muted-foreground">{t.phone_masked}</p>
              <p className="line-clamp-1 text-xs text-muted-foreground">
                {t.last?.body ?? "No messages"}
              </p>
            </button>
          ))}
        </aside>
        <section className="flex flex-col bg-[#efeae2]">
          <header className="flex items-center gap-2 border-b border-border bg-card px-4 py-2.5">
            <MessageSquareText className="h-4 w-4 text-primary" />
            <span className="font-medium">{thread?.name_masked ?? "—"}</span>
            <span className="font-mono text-xs text-muted-foreground">{thread?.phone_masked}</span>
          </header>
          <div className="flex-1 space-y-2 overflow-y-auto p-4">
            {messages.map((m) => (
              <div
                key={m.id}
                className={cn("flex", m.direction === "in" ? "justify-end" : "justify-start")}
              >
                <div
                  className={cn(
                    "max-w-[75%] whitespace-pre-line rounded-lg px-3 py-1.5 text-sm shadow-sm",
                    m.direction === "in" ? "bg-[#d9fdd3]" : "bg-white",
                    m.channel === "sms" && "border border-dashed border-muted-foreground/40",
                  )}
                >
                  {m.channel === "sms" && (
                    <p className="text-[10px] font-semibold uppercase text-muted-foreground">
                      SMS fallback
                    </p>
                  )}
                  {m.body}
                  <span className="ml-2 inline-flex items-center gap-0.5 align-bottom text-[10px] text-muted-foreground">
                    {clock(m.created_at)}
                    {m.status === "failed" ? (
                      <span className="text-destructive">· not delivered</span>
                    ) : (
                      m.direction === "out" && (
                        <CheckCheck
                          className={cn("h-3 w-3", m.status === "read" && "text-sky-500")}
                        />
                      )
                    )}
                  </span>
                </div>
              </div>
            ))}
            <div ref={bottom} />
          </div>
          <form
            className="flex gap-2 border-t border-border bg-card p-2"
            onSubmit={(e) => {
              e.preventDefault();
              send();
            }}
          >
            <input
              value={draft}
              onChange={(e) => setDraft(e.target.value)}
              placeholder="Type a message (Kannada, Hindi or English)"
              className="flex-1 rounded-full border border-border px-4 py-2 text-sm outline-none focus:border-primary"
            />
            <button
              disabled={sending || !draft.trim()}
              className="grid h-9 w-9 place-items-center rounded-full bg-primary text-primary-foreground disabled:opacity-50"
              aria-label="Send"
            >
              <Send className="h-4 w-4" />
            </button>
          </form>
        </section>
      </Card>
    </div>
  );
}
