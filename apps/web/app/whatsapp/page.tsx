"use client";

import { useCallback, useEffect, useRef, useState } from "react";
import {
  AlarmClock,
  CalendarCheck,
  CheckCheck,
  ClipboardList,
  Languages,
  MessageSquareText,
  NotebookPen,
  PhoneCall,
  Pill,
  Plus,
  RefreshCw,
  Send,
  Ticket,
} from "lucide-react";
import { DemoCues } from "@/components/DemoCues";
import { KeyNotSetBanner } from "@/components/KeyNotSetBanner";
import { Switch } from "@/components/ui/switch";
import { api } from "@/lib/api";
import { CHAT_ANY, CHAT_SCENARIOS, cueEnglish } from "@/lib/demo";
import { translate, type MessageKey } from "@/lib/i18n";
import type { Lang, OutboxTemplate, SimMessage, TranslateItem, WhatsAppThread } from "@/lib/types";
import { LANG_LABEL, clock, cn } from "@/lib/utils";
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
    tone: "bg-[#1c5d7a]",
    dropFirstLine: true,
  },
  prep_instructions: {
    icon: ClipboardList,
    title: "wa_prep",
    tone: "bg-[#2f6690]",
    dropFirstLine: true,
  },
  token_update: { icon: Ticket, title: "wa_token", tone: "bg-[#b26a00]" },
  reschedule_link: { icon: RefreshCw, title: "wa_reschedule_info", tone: "bg-[#5b4ea8]" },
  callback_created: { icon: PhoneCall, title: "wa_callback", tone: "bg-[#4b5563]" },
  visit_reminder: { icon: AlarmClock, title: "wa_reminder", tone: "bg-[#3d5a80]" },
  visit_notes: { icon: NotebookPen, title: "wa_visit_notes", tone: "bg-[#1c5d7a]" },
  medicine_reminder: { icon: Pill, title: "wa_medicine", tone: "bg-[#9b3d5a]" },
};

/** The open thread while the first message from a typed number is not sent yet. */
const NEW_THREAD = "new";
const UNKNOWN = "Unknown number";
const digitsOf = (phone: string) => phone.replace(/\D/g, "");

const NATIVE: Record<Lang, string> = { kn: "ಕನ್ನಡ", hi: "हिन्दी", en: "English" };

// What the cue lines and the "change time" button say, in English.
const CUES = cueEnglish();
(["kn", "hi"] as const).forEach((l) =>
  CUES.set(translate(l, "reschedule_request"), translate("en", "reschedule_request")),
);

/** The body to show: the original, or its English when the switch is on. */
function useBody(english: boolean, tr: Map<string, TranslateItem>) {
  return (body: string): { text: string; note: string | null } => {
    if (!english) return { text: body, note: null };
    const cue = CUES.get(body.trim());
    if (cue) return { text: cue, note: "translated" };
    const item = tr.get(body);
    if (!item) return { text: body, note: "translating…" };
    if (item.source === "same") return { text: body, note: null };
    if (item.en)
      return {
        text: item.en,
        note: item.source === "llm" ? "translated by the LLM" : "translated",
      };
    return { text: body, note: "no English copy: needs the LLM key" };
  };
}

/** A delivered hospital update (outbox template) shown as a WhatsApp-style card. */
function UpdateCard({
  m,
  lang,
  body,
  note,
  onReschedule,
}: {
  m: SimMessage;
  lang: Lang;
  body: string;
  note: string | null;
  onReschedule?: () => void;
}) {
  const card = (m.template && CARD[m.template]) || {
    icon: MessageSquareText,
    title: "wa_update" as MessageKey,
    tone: "bg-primary",
  };
  const Icon = card.icon;
  const lines = body.split("\n");
  const shown = (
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
      <p className="whitespace-pre-wrap px-3 py-2 text-sm">{shown}</p>
      {m.template === "booking_confirmed" && m.status !== "failed" && onReschedule && (
        <button
          onClick={onReschedule}
          className="flex w-full items-center justify-center gap-1.5 border-t border-border py-2 text-sm font-medium text-[#1c5d7a] hover:bg-muted"
        >
          <RefreshCw className="h-3.5 w-3.5" /> {translate(lang, "wa_tap_reschedule")}
        </button>
      )}
      <p className="px-3 pb-1.5 text-right text-[10px] text-muted-foreground">
        {note && <span className="mr-1 italic">{note} ·</span>}
        {clock(m.created_at)}
        {m.status === "failed" && <span className="text-destructive"> · not delivered</span>}
      </p>
    </div>
  );
}

function EnglishSwitch({ on, onChange }: { on: boolean; onChange: (v: boolean) => void }) {
  return (
    <label
      className={cn(
        "inline-flex cursor-pointer select-none items-center gap-2 rounded-full border py-1 pl-2.5 pr-1 text-xs font-medium transition-colors",
        on ? "border-primary/40 bg-accent text-primary" : "border-border text-muted-foreground",
      )}
      title="Show every message in English. Patients still receive their own language."
    >
      <Languages className="h-3.5 w-3.5" aria-hidden />
      Show in English
      <Switch checked={on} onChange={onChange} size="sm" />
    </label>
  );
}

export default function WhatsAppPage() {
  const [threads, setThreads] = useState<WhatsAppThread[]>([]);
  const [active, setActive] = useState<string | null>(null);
  const [messages, setMessages] = useState<SimMessage[]>([]);
  const [draft, setDraft] = useState("");
  const [sending, setSending] = useState(false);
  const [pending, setPending] = useState<string | null>(null);
  const [english, setEnglish] = useState(false);
  const [tr, setTr] = useState<Map<string, TranslateItem>>(new Map());
  // Numbers typed here, by thread id. The api stores only a hash, so it cannot give them back.
  const [phones, setPhones] = useState<Record<string, string>>({});
  const [typed, setTyped] = useState<string | null>(null); // the "New number" box; null = closed
  const [failed, setFailed] = useState(false);
  const bottom = useRef<HTMLDivElement>(null);
  const input = useRef<HTMLInputElement>(null);

  const loadThreads = useCallback(
    () =>
      api
        .waThreads()
        .then((t) => {
          setThreads(t);
          setActive((a) => a ?? t[0]?.thread_id ?? null);
        })
        .catch(() => {}),
    [],
  );
  const loadMessages = useCallback(() => {
    if (active === NEW_THREAD) setMessages([]);
    else if (active)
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
    // Scroll only the message pane (scrollIntoView would also scroll the outer page).
    const pane = bottom.current?.parentElement;
    if (pane) pane.scrollTop = pane.scrollHeight;
  }, [messages, pending, sending, english]);
  useLiveEvents((e) => {
    if ((e.type === "whatsapp.message" || e.type === "outbox.sent") && !e.replay) {
      loadThreads();
      loadMessages();
    }
  });

  // English view: translate what is on screen that we have not translated yet.
  useEffect(() => {
    if (!english) return;
    const missing = Array.from(new Set(messages.map((m) => m.body))).filter((b) => !tr.has(b));
    if (missing.length === 0) return;
    api
      .translate(missing)
      .then((r) =>
        setTr((prev) => {
          const next = new Map(prev);
          r.items.forEach((i) => next.set(i.text, i));
          return next;
        }),
      )
      .catch(() =>
        setTr((prev) => {
          const next = new Map(prev);
          missing.forEach((b) => next.set(b, { text: b, en: null, source: null }));
          return next;
        }),
      );
  }, [english, messages, tr]);

  const thread = threads.find((t) => t.thread_id === active);
  const phone = active ? phones[active] : undefined;
  // An unknown number that was typed in another browser: nobody here knows it.
  const lostPhone = !!thread && thread.patient_id === null && !phone;

  const startChat = () => {
    if (!typed || digitsOf(typed).length < 10) return;
    setPhones((p) => ({ ...p, [NEW_THREAD]: typed }));
    setActive(NEW_THREAD);
    setTyped(null);
    input.current?.focus();
  };

  const send = async (text: string = draft) => {
    const body = text.trim();
    if (!active || !body || sending || lostPhone) return;
    setSending(true);
    setFailed(false);
    setPending(body); // shown at once; the reply takes 1-5 s with tools
    setDraft("");
    try {
      const r = phone ? await api.waSendFrom(phone, body) : await api.waSend(active, body);
      if (phone) setPhones((p) => ({ ...p, [r.thread_id]: phone }));
      // A new number gets its thread now, and moves to the patient's once it is registered.
      setActive((a) => (a === active ? r.thread_id : a));
    } catch {
      setDraft(body);
      setFailed(true);
    } finally {
      setPending(null);
      setSending(false);
      loadMessages();
      loadThreads();
    }
  };

  const lang: Lang = thread?.lang ?? (active === NEW_THREAD ? "en" : "kn");
  const name = thread ? (thread.name_masked ?? UNKNOWN) : active === NEW_THREAD ? UNKNOWN : "—";
  const shownLang: Lang = english ? "en" : lang;
  const bodyOf = useBody(english, tr);
  const scenario = active ? CHAT_SCENARIOS[active] : undefined;
  const use = (text: string) => {
    setDraft(text);
    input.current?.focus();
  };

  return (
    <div className="space-y-4">
      <div className="flex flex-wrap items-end justify-between gap-3">
        <div>
          <h1 className="text-2xl font-semibold tracking-tight">WhatsApp</h1>
          <p className="text-sm text-muted-foreground">
            You are typing as the patient. It runs on the same engine as the phone call, so a chat
            picks up where a call left off.
          </p>
        </div>
      </div>
      <KeyNotSetBanner keys={["WHATSAPP", "LLM"]} />

      <div className="grid gap-4 xl:grid-cols-[minmax(0,1fr)_320px]">
        <div className="grid overflow-hidden rounded-xl border border-border bg-card shadow-[0_1px_2px_rgba(16,24,40,0.04)] md:h-[640px] md:grid-cols-[230px_minmax(0,1fr)]">
          <aside className="max-h-44 overflow-y-auto border-b border-border md:max-h-none md:border-b-0 md:border-r">
            {typed === null ? (
              <button
                onClick={() => setTyped("")}
                className="flex w-full items-center gap-1.5 border-b border-border px-3 py-2.5 text-left text-sm font-medium text-primary hover:bg-muted/60"
              >
                <Plus className="h-4 w-4" /> New number
              </button>
            ) : (
              <form
                className="space-y-1.5 border-b border-border px-3 py-2.5"
                onSubmit={(e) => {
                  e.preventDefault();
                  startChat();
                }}
              >
                <label className="block text-xs text-muted-foreground" htmlFor="new-number">
                  Write from a number that is not on record. Use a made-up one.
                </label>
                <div className="flex gap-1.5">
                  <input
                    id="new-number"
                    autoFocus
                    type="tel"
                    value={typed}
                    onChange={(e) => setTyped(e.target.value)}
                    placeholder="10 digits"
                    className="min-w-0 flex-1 rounded-md border border-border px-2 py-1 font-mono text-sm outline-none focus:border-primary"
                  />
                  <button
                    disabled={digitsOf(typed).length < 10}
                    className="rounded-md bg-primary px-2.5 text-xs font-medium text-primary-foreground disabled:opacity-50"
                  >
                    Start
                  </button>
                </div>
              </form>
            )}
            {threads.map((t) => (
              <button
                key={t.thread_id}
                onClick={() => setActive(t.thread_id)}
                className={cn(
                  "block w-full border-b border-border px-3 py-2.5 text-left transition-colors hover:bg-muted/60",
                  active === t.thread_id && "bg-muted",
                )}
              >
                <div className="flex items-center justify-between gap-2">
                  <span className="truncate text-sm font-medium">{t.name_masked ?? UNKNOWN}</span>
                  <span className="shrink-0 text-[11px] text-muted-foreground">
                    {t.last && clock(t.last.created_at)}
                  </span>
                </div>
                <p className="flex items-center gap-1.5 text-[11px] text-muted-foreground">
                  <span className="font-mono">{t.phone_masked}</span>
                  <span>· {NATIVE[t.lang] ?? t.lang}</span>
                </p>
                <p className="line-clamp-1 text-xs text-muted-foreground">
                  {t.last?.body ?? "No messages yet"}
                </p>
              </button>
            ))}
          </aside>
          <section className="flex h-[560px] min-h-0 flex-col bg-[#efeae2] md:h-auto">
            <header className="flex flex-wrap items-center gap-x-3 gap-y-1 border-b border-border bg-card px-4 py-2.5">
              <span className="font-medium">{name}</span>
              <span className="font-mono text-xs text-muted-foreground">
                {thread?.phone_masked ?? (phone && `••••${digitsOf(phone).slice(-4)}`)}
              </span>
              {thread && (
                <span className="rounded-full bg-muted px-2 py-0.5 text-[11px] text-muted-foreground">
                  writes in {LANG_LABEL[thread.lang]}
                </span>
              )}
              <span className="ml-auto">
                {lang !== "en" && <EnglishSwitch on={english} onChange={setEnglish} />}
              </span>
            </header>
            {english && lang !== "en" && (
              <p className="border-b border-[#d9e6e3] bg-accent px-4 py-1.5 text-xs text-primary">
                Showing English for the demo only. {thread?.name_masked ?? "This caller"} gets every
                message in {LANG_LABEL[lang]}, the language they chose.
              </p>
            )}
            <div className="min-h-0 flex-1 space-y-2 overflow-y-auto p-4">
              {messages.map((m) => {
                const { text, note } = bodyOf(m.body);
                // SMS has no cards: an SMS fallback is a plain message even with a template.
                return m.direction === "out" && m.template && m.channel === "whatsapp" ? (
                  <div key={m.id} className="flex justify-start">
                    <UpdateCard
                      m={m}
                      lang={shownLang}
                      body={text}
                      note={note}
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
                      {text}
                      <span className="ml-2 inline-flex items-center gap-0.5 align-bottom text-[10px] text-muted-foreground">
                        {note && <span className="mr-1 italic">{note} ·</span>}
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
                );
              })}
              {messages.length === 0 && (
                <p className="pt-10 text-center text-sm text-muted-foreground">
                  No messages yet. Pick a line from “Things to try”, or type your own.
                </p>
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
                    {translate(shownLang, "typing")}
                  </div>
                </div>
              )}
              <div ref={bottom} />
            </div>
            {(lostPhone || failed) && (
              <p className="border-t border-border bg-card px-4 pt-2 text-xs text-muted-foreground">
                {lostPhone
                  ? "Anshin keeps only the last four digits of this number. To go on, type the number again under “New number”."
                  : "The message was not sent. Try again."}
              </p>
            )}
            <form
              className="flex gap-2 border-t border-border bg-card p-2"
              onSubmit={(e) => {
                e.preventDefault();
                send();
              }}
            >
              <input
                ref={input}
                value={draft}
                onChange={(e) => setDraft(e.target.value)}
                placeholder={translate(lang, "type_message")}
                className="flex-1 rounded-full border border-border px-4 py-2 text-sm outline-none focus:border-primary"
              />
              <button
                disabled={sending || lostPhone || !draft.trim()}
                className="grid h-9 w-9 place-items-center rounded-full bg-primary text-primary-foreground disabled:opacity-50"
                aria-label="Send"
              >
                <Send className="h-4 w-4" />
              </button>
            </form>
          </section>
        </div>

        <DemoCues
          key={active ?? "none"}
          scenarios={scenario ? [scenario] : []}
          extra={CHAT_ANY}
          lang={lang}
          onUse={use}
          footer={<>Tap a line to put it in the message box, then press send.</>}
        />
      </div>
    </div>
  );
}
