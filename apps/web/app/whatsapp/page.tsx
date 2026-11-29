"use client";

import { useCallback, useEffect, useRef, useState } from "react";
import {
  AlarmClock,
  NotebookPen,
  Pill,
  CalendarCheck,
  CheckCheck,
  ClipboardList,
  MessageSquareText,
  PhoneCall,
  RefreshCw,
  Send,
  Ticket,
} from "lucide-react";
import { KeyNotSetBanner } from "@/components/KeyNotSetBanner";
import { Card } from "@/components/ui/card";
import { api } from "@/lib/api";
import { translate, type MessageKey } from "@/lib/i18n";
import type { Lang, OutboxTemplate, SimMessage, WhatsAppThread } from "@/lib/types";
import { clock, cn } from "@/lib/utils";
import { useLiveEvents } from "@/lib/ws";

const CARD: Partial<
  Record<
    OutboxTemplate,
    { icon: typeof Ticket; title: MessageKey; tone: string; dropFirstLine?: boolean }
  >
> = {
  booking_confirmed: {
    icon: CalendarCheck,
    title: "wa_confirmed",
    tone: "bg-emerald-600",
    dropFirstLine: true,
  },
  prep_instructions: {
    icon: ClipboardList,
    title: "wa_prep",
    tone: "bg-sky-600",
    dropFirstLine: true,
  },
  token_update: { icon: Ticket, title: "wa_token", tone: "bg-amber-600" },
  reschedule_link: { icon: RefreshCw, title: "wa_reschedule_info", tone: "bg-violet-600" },
  callback_created: { icon: PhoneCall, title: "wa_callback", tone: "bg-slate-600" },
  visit_reminder: { icon: AlarmClock, title: "wa_reminder", tone: "bg-indigo-600" },
  visit_notes: { icon: NotebookPen, title: "wa_visit_notes", tone: "bg-teal-700" },
  medicine_reminder: { icon: Pill, title: "wa_medicine", tone: "bg-rose-600" },
};

/** A delivered hospital update (outbox template) shown as a WhatsApp-style card. */
function UpdateCard({
  m,
  lang,
  onReschedule,
}: {
  m: SimMessage;
  lang: Lang;
  onReschedule?: () => void;
}) {
  const card = (m.template && CARD[m.template]) || {
    icon: MessageSquareText,
    title: "wa_update" as MessageKey,
    tone: "bg-primary",
  };
  const Icon = card.icon;
  const lines = m.body.split("\n");
  const body = (
    "dropFirstLine" in card && card.dropFirstLine && lines.length > 1 ? lines.slice(1) : lines
  ).join("\n");
  return (
    <div className="w-[300px] overflow-hidden rounded-lg bg-white shadow-sm">
      <div
        className={cn(
          "flex items-center gap-2 px-3 py-2 text-sm font-semibold text-white",
          card.tone,
        )}
      >
        <Icon className="h-4 w-4" />
        {translate(lang, card.title)}
      </div>
      <p className="whitespace-pre-wrap px-3 py-2 text-sm">{body}</p>
      {m.template === "booking_confirmed" && m.status !== "failed" && onReschedule && (
        <button
          onClick={onReschedule}
          className="flex w-full items-center justify-center gap-1.5 border-t border-border py-2 text-sm font-medium text-sky-700 hover:bg-muted"
        >
          <RefreshCw className="h-3.5 w-3.5" /> {translate(lang, "wa_tap_reschedule")}
        </button>
      )}
      <p className="px-3 pb-1.5 text-right text-[10px] text-muted-foreground">
        {clock(m.created_at)}
        {m.status === "failed" && <span className="text-destructive"> · not delivered</span>}
      </p>
    </div>
  );
}

export default function WhatsAppPage() {
  const [threads, setThreads] = useState<WhatsAppThread[]>([]);
  const [active, setActive] = useState<string | null>(null);
  const [messages, setMessages] = useState<SimMessage[]>([]);
  const [draft, setDraft] = useState("");
  const [sending, setSending] = useState(false);
  const [pending, setPending] = useState<string | null>(null);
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
  useEffect(() => {
    // Scroll only the message pane (scrollIntoView would also scroll the outer card).
    const pane = bottom.current?.parentElement;
    if (pane) pane.scrollTop = pane.scrollHeight;
  }, [messages, pending, sending]);
  useLiveEvents((e) => {
    if ((e.type === "whatsapp.message" || e.type === "outbox.sent") && !e.replay) {
      loadThreads();
      loadMessages();
    }
  });

  const send = async (text: string = draft) => {
    const body = text.trim();
    if (!active || !body || sending) return;
    setSending(true);
    setPending(body); // shown at once; the reply takes 1-5 s with tools
    setDraft("");
    try {
      await api.waSend(active, body);
    } catch {
      setDraft(body);
    } finally {
      setPending(null);
      setSending(false);
      loadMessages();
      loadThreads();
    }
  };

  const thread = threads.find((t) => t.patient_id === active);
  const lang: Lang = thread?.lang ?? "kn";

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
        <section className="flex min-h-0 flex-col bg-[#efeae2]">
          <header className="flex items-center gap-2 border-b border-border bg-card px-4 py-2.5">
            <MessageSquareText className="h-4 w-4 text-primary" />
            <span className="font-medium">{thread?.name_masked ?? "—"}</span>
            <span className="font-mono text-xs text-muted-foreground">{thread?.phone_masked}</span>
          </header>
          <div className="min-h-0 flex-1 space-y-2 overflow-y-auto p-4">
            {messages.map((m) =>
              // SMS has no cards: an SMS fallback is a plain message even with a template.
              m.direction === "out" && m.template && m.channel === "whatsapp" ? (
                <div key={m.id} className="flex justify-start">
                  <UpdateCard
                    m={m}
                    lang={lang}
                    onReschedule={() => send(translate(lang, "reschedule_request"))}
                  />
                </div>
              ) : (
                <div
                  key={m.id}
                  className={cn("flex", m.direction === "in" ? "justify-end" : "justify-start")}
                >
                  <div
                    className={cn(
                      "max-w-[75%] whitespace-pre-wrap rounded-lg px-3 py-1.5 text-sm shadow-sm",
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
              ),
            )}
            {pending && (
              <div className="flex justify-end">
                <div className="max-w-[75%] whitespace-pre-wrap rounded-lg bg-[#d9fdd3] px-3 py-1.5 text-sm opacity-70 shadow-sm">
                  {pending}
                </div>
              </div>
            )}
            {sending && (
              <div className="flex justify-start">
                <div className="flex items-center gap-2 rounded-lg bg-white px-3 py-2 text-xs text-muted-foreground shadow-sm">
                  <span className="flex gap-0.5">
                    <span className="h-1.5 w-1.5 animate-bounce rounded-full bg-muted-foreground [animation-delay:-0.3s]" />
                    <span className="h-1.5 w-1.5 animate-bounce rounded-full bg-muted-foreground [animation-delay:-0.15s]" />
                    <span className="h-1.5 w-1.5 animate-bounce rounded-full bg-muted-foreground" />
                  </span>
                  {translate(lang, "typing")}
                </div>
              </div>
            )}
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
              placeholder={translate(lang, "type_message")}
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
