"use client";

import Link from "next/link";
import { useCallback, useEffect, useMemo, useRef, useState } from "react";
import {
  ArrowRight,
  CheckCircle2,
  MessageCircle,
  Phone,
  PhoneIncoming,
  PhoneOutgoing,
  Siren,
} from "lucide-react";
import { DemoCodes } from "@/components/DemoCodes";
import { KeyNotSetBanner } from "@/components/KeyNotSetBanner";
import { MaskedField } from "@/components/MaskedField";
import { OutboxList } from "@/components/OutboxList";
import { Badge } from "@/components/ui/badge";
import { Button } from "@/components/ui/button";
import { EmptyState, Section, Segmented } from "@/components/ui/card";
import { api } from "@/lib/api";
import { useArrivals, useNow } from "@/lib/hooks";
import { isSample, outcomeOf, stateNow } from "@/lib/labels";
import type {
  CallbackTicket,
  CallSummary,
  Escalation,
  EventType,
  OutboxItem,
  Stats,
} from "@/lib/types";
import { LANG_LABEL, clock, cn, duration, elapsed, timeAgo, waited } from "@/lib/utils";
import { useLiveEvents } from "@/lib/ws";

// Events after which the lists may have changed. A callback ticket has no event of its
// own: it is opened inside a tool call or a turn, so the turn's reply is the signal.
const RELOAD_ON = new Set<EventType>([
  "call.started",
  "call.ended",
  "escalation.created",
  "escalation.updated",
  "journey.state_changed",
  "tool.result",
  "turn.reply",
  "whatsapp.message",
  "outbox.sent",
]);
const RELOAD_DEBOUNCE_MS = 400;

const TONE = {
  success: "success",
  warning: "warning",
  danger: "destructive",
  muted: "muted",
} as const;

/** The API masks names; "—" means the caller was never identified. */
function who(masked: string | null | undefined): string {
  return !masked || masked === "—" ? "Unknown caller" : masked;
}

function SampleTag({ id }: { id: string | null | undefined }) {
  if (!isSample(id)) return null;
  return (
    <span className="ml-2 rounded bg-muted px-1.5 py-0.5 text-[11px] font-normal text-muted-foreground">
      Sample
    </span>
  );
}

function LiveIndicator({ connected, updatedAt }: { connected: boolean; updatedAt: number }) {
  useNow(5000); // re-render so "updated … ago" stays true
  return (
    <span className="inline-flex items-center gap-2 text-xs text-muted-foreground">
      <span className="relative flex h-2 w-2">
        {connected && (
          <span className="absolute inline-flex h-full w-full animate-ping rounded-full bg-success/50" />
        )}
        <span
          className={cn(
            "relative inline-flex h-2 w-2 rounded-full",
            connected ? "bg-success" : "bg-muted-foreground/50",
          )}
        />
      </span>
      {connected ? "Live" : "Reconnecting…"}
      {updatedAt > 0 && <span>· updated {timeAgo(new Date(updatedAt).toISOString())}</span>}
    </span>
  );
}

/** B-07: how fast a person came to an urgent case. "Dropped" must stay 0. */
function Handoffs({ stats }: { stats: Stats | null }) {
  if (!stats?.urgent_cases) return null;
  const median = stats.median_time_to_person_s;
  return (
    <p className="flex flex-wrap items-center gap-x-5 gap-y-1 px-1 text-sm text-muted-foreground">
      <span>
        Urgent calls <b className="font-semibold text-foreground">{stats.urgent_cases}</b>
      </span>
      <span>
        Median time to a person{" "}
        <b className="font-semibold tabular-nums text-foreground">
          {median == null ? "nobody has joined yet" : duration(median)}
        </b>
      </span>
      <span className={cn(stats.dropped_handoffs > 0 && "font-medium text-destructive")}>
        Dropped handoffs{" "}
        <b
          className={cn(
            "font-semibold",
            stats.dropped_handoffs > 0 ? "text-destructive" : "text-foreground",
          )}
        >
          {stats.dropped_handoffs}
        </b>
      </span>
    </p>
  );
}

function Summary({ stats, openCases }: { stats: Stats | null; openCases: number }) {
  const items: { label: string; value: number | string; hint: string }[] = [
    {
      label: "Calls",
      value: stats?.calls_today ?? "—",
      hint: stats?.live_calls ? `${stats.live_calls} on the line now` : "none on the line",
    },
    {
      label: "Booked or moved",
      value: stats?.bookings_today ?? "—",
      hint: "confirmed on WhatsApp",
    },
    {
      label: "Sent to the nurse",
      value: stats?.sent_to_nurse_today ?? "—",
      // open or taken but not closed yet: the same cases as "Needs you now"
      hint: openCases ? `${openCases} still open` : "all handled",
    },
    {
      label: "Callbacks to make",
      value: stats?.open_callbacks ?? "—",
      hint: "promised to patients",
    },
  ];
  return (
    <div className="grid grid-cols-2 divide-border overflow-hidden rounded-xl border border-border bg-card sm:grid-cols-4 sm:divide-x">
      {items.map((i) => (
        <div key={i.label} className="px-5 py-3.5">
          <p className="text-[13px] text-muted-foreground">{i.label}</p>
          <p className="mt-0.5 text-2xl font-semibold tabular-nums">{i.value}</p>
          <p className="text-xs text-muted-foreground">{i.hint}</p>
        </div>
      ))}
    </div>
  );
}

/** One thing a person has to do: a nurse case or a callback. */
function NeedsYou({
  cases,
  callbacks,
  fresh,
  reload,
}: {
  cases: Escalation[];
  callbacks: CallbackTicket[];
  fresh: Set<string>;
  reload: () => void;
}) {
  const now = useNow(30000);
  if (cases.length === 0 && callbacks.length === 0)
    return (
      <EmptyState icon={CheckCircle2} title="All clear">
        No one is waiting for a person right now. When Anshin hands over a call or promises a
        callback, it shows up here first.
      </EmptyState>
    );
  return (
    <ul className="divide-y divide-border overflow-hidden rounded-xl border border-border bg-card">
      {cases.map((e) => {
        const high = e.urgency === "HIGH";
        return (
          <li
            key={e.id}
            className={cn(
              "flex items-start gap-3 px-4 py-3 sm:items-center",
              fresh.has(e.id) && "animate-arrive",
            )}
          >
            <span
              className={cn(
                "grid h-8 w-8 shrink-0 place-items-center rounded-full",
                high
                  ? "bg-destructive-soft text-destructive"
                  : "bg-warning-soft text-warning-foreground",
              )}
            >
              <Siren className="h-4 w-4" />
            </span>
            <div className="flex min-w-0 flex-1 flex-wrap items-center gap-x-4 gap-y-2">
              <div className="min-w-0 flex-1 basis-64">
                <p className="text-sm">
                  <span className="font-semibold">
                    {e.summary.patient_label ?? "Unknown caller"}
                  </span>
                  <SampleTag id={e.call_id} />
                  <span className="text-muted-foreground">
                    {" "}
                    · {e.target === "duty_nurse" ? "for the duty nurse" : "for the front desk"}
                  </span>
                </p>
                <p className="truncate text-sm text-muted-foreground">
                  {e.summary.reason ?? e.reason}
                </p>
              </div>
              <div className="flex shrink-0 items-center gap-3">
                <span className="text-xs text-muted-foreground">
                  {e.status === "accepted" && e.accepted_by
                    ? `taken by ${e.accepted_by}`
                    : `waiting ${waited(e.created_at, now)}`}
                </span>
                <Button asChild size="sm" variant={high ? "destructive" : "outline"}>
                  <Link href={`/dashboard/nurse#${e.id}`}>
                    Open case <ArrowRight className="h-3.5 w-3.5" />
                  </Link>
                </Button>
              </div>
            </div>
          </li>
        );
      })}
      {callbacks.map((c) => {
        const overdue = c.due_at != null && new Date(c.due_at).getTime() < now;
        return (
          <li
            key={c.id}
            className={cn(
              "flex items-start gap-3 px-4 py-3 sm:items-center",
              fresh.has(c.id) && "animate-arrive",
            )}
          >
            <span className="grid h-8 w-8 shrink-0 place-items-center rounded-full bg-warning-soft text-warning-foreground">
              <PhoneOutgoing className="h-4 w-4" />
            </span>
            <div className="flex min-w-0 flex-1 flex-wrap items-center gap-x-4 gap-y-2">
              <div className="min-w-0 flex-1 basis-64">
                <p className="text-sm">
                  <span className="font-semibold">
                    Call back {c.patient_masked ?? "an unknown caller"}
                  </span>
                  <SampleTag id={c.call_id} />
                  {c.lang && (
                    <span className="text-muted-foreground"> · in {LANG_LABEL[c.lang]}</span>
                  )}
                </p>
                <p className="truncate text-sm text-muted-foreground first-letter:uppercase">
                  {c.reason}
                </p>
              </div>
              <div className="flex min-w-0 flex-wrap items-center gap-x-3 gap-y-1.5">
                <span
                  className={cn(
                    "text-xs",
                    overdue ? "font-medium text-destructive" : "text-muted-foreground",
                  )}
                >
                  {c.due_at
                    ? overdue
                      ? `overdue since ${clock(c.due_at)}`
                      : `by ${clock(c.due_at)}`
                    : ""}
                </span>
                {c.phone_masked ? (
                  <div>
                    <MaskedField
                      label="Phone"
                      masked={c.phone_masked}
                      of={{ callback_id: c.id }}
                      field="phone"
                      compact
                    />
                  </div>
                ) : (
                  c.call_id && (
                    <Button asChild size="sm" variant="outline">
                      <Link href={`/dashboard/calls/${c.call_id}`}>Open call</Link>
                    </Button>
                  )
                )}
                <Button
                  size="sm"
                  variant="outline"
                  onClick={() => api.closeCallback(c.id, "front-desk-1").finally(reload)}
                >
                  Called back
                </Button>
              </div>
            </div>
          </li>
        );
      })}
    </ul>
  );
}

function OnTheLine({ calls, fresh }: { calls: CallSummary[]; fresh: Set<string> }) {
  const now = useNow(1000);
  if (calls.length === 0)
    return (
      <EmptyState icon={Phone} title="No one on the line">
        Switch to the Patient view and{" "}
        <Link href="/call" className="font-medium text-primary hover:underline">
          call the hospital
        </Link>
        . The call appears here as it happens.
      </EmptyState>
    );
  return (
    <ul className="divide-y divide-border overflow-hidden rounded-xl border border-border bg-card">
      {calls.map((c) => (
        <li key={c.id} className={cn(fresh.has(c.id) && "animate-arrive")}>
          <Link
            href={`/dashboard/calls/${c.id}`}
            className="flex items-center gap-4 px-4 py-3 transition-colors hover:bg-muted/50"
          >
            <span className="relative grid h-8 w-8 shrink-0 place-items-center rounded-full bg-accent text-primary">
              <PhoneIncoming className="h-4 w-4" />
              <span className="absolute -right-0.5 -top-0.5 h-2.5 w-2.5 animate-pulse rounded-full border-2 border-card bg-success" />
            </span>
            <div className="min-w-0 flex-1">
              <p className="text-sm font-semibold">{who(c.patient_masked)}</p>
              <p className="text-sm text-muted-foreground">
                {stateNow(c.state)} · {LANG_LABEL[c.lang] ?? c.lang}
              </p>
            </div>
            {c.urgency && c.urgency !== "LOW" && (
              <Badge variant={c.urgency === "HIGH" ? "destructive" : "warning"}>
                {c.urgency === "HIGH" ? "Urgent" : "Needs care"}
              </Badge>
            )}
            <span className="font-mono text-sm tabular-nums text-muted-foreground">
              {elapsed(c.started_at, now)}
            </span>
            <ArrowRight className="h-4 w-4 text-muted-foreground" />
          </Link>
        </li>
      ))}
    </ul>
  );
}

function TodayCalls({ calls, fresh }: { calls: CallSummary[]; fresh: Set<string> }) {
  if (calls.length === 0)
    return (
      <EmptyState icon={Phone} title="No calls yet today">
        Finished calls are listed here with what happened on each.
      </EmptyState>
    );
  return (
    <ul className="divide-y divide-border overflow-hidden rounded-xl border border-border bg-card">
      {calls.map((c) => {
        const out = outcomeOf(c.outcome);
        const Channel = c.channel === "whatsapp" ? MessageCircle : Phone;
        return (
          <li key={c.id} className={cn(fresh.has(c.id) && "animate-arrive")}>
            <Link
              href={`/dashboard/calls/${c.id}`}
              className="grid grid-cols-[4.5rem_minmax(0,1fr)_auto] items-center gap-x-4 gap-y-0.5 px-4 py-2.5 text-sm transition-colors hover:bg-muted/50 sm:grid-cols-[4.5rem_minmax(0,1.3fr)_minmax(0,1fr)_6rem_3.5rem]"
            >
              <span className="whitespace-nowrap font-mono text-xs tabular-nums text-muted-foreground">
                {clock(c.started_at)}
              </span>
              <span className="min-w-0">
                <span className="font-medium">{who(c.patient_masked)}</span>
                {c.caller_relation && c.caller_relation !== "self" && (
                  <span className="text-muted-foreground"> · called by {c.caller_relation}</span>
                )}
                <SampleTag id={c.id} />
              </span>
              <span className="justify-self-end sm:justify-self-start">
                <Badge variant={TONE[out.tone]}>{out.label}</Badge>
              </span>
              <span className="hidden items-center gap-1.5 text-muted-foreground sm:flex">
                <Channel className="h-3.5 w-3.5" />
                {LANG_LABEL[c.lang] ?? c.lang}
              </span>
              <span className="hidden text-right font-mono text-xs tabular-nums text-muted-foreground sm:block">
                {duration(c.duration_s)}
              </span>
            </Link>
          </li>
        );
      })}
    </ul>
  );
}

export default function DashboardPage() {
  const [stats, setStats] = useState<Stats | null>(null);
  const [calls, setCalls] = useState<CallSummary[]>([]);
  const [cases, setCases] = useState<Escalation[]>([]);
  const [callbacks, setCallbacks] = useState<CallbackTicket[]>([]);
  const [outbox, setOutbox] = useState<OutboxItem[]>([]);
  const [updatedAt, setUpdatedAt] = useState(0);
  const [tab, setTab] = useState<"calls" | "messages">("calls");
  const reloadTimer = useRef<ReturnType<typeof setTimeout> | null>(null);

  const load = useCallback(() => {
    Promise.allSettled([
      api.stats().then(setStats),
      api.calls().then(setCalls),
      api.nurseQueue().then(setCases),
      api.callbacks().then(setCallbacks),
      api.outbox().then(setOutbox),
    ]).then(() => setUpdatedAt(Date.now()));
  }, []);
  useEffect(load, [load]);
  useEffect(() => {
    const t = setInterval(load, 30000); // relative times and due callbacks stay right
    return () => {
      clearInterval(t);
      if (reloadTimer.current) clearTimeout(reloadTimer.current);
    };
  }, [load]);

  const { connected } = useLiveEvents((e) => {
    if (e.replay || !RELOAD_ON.has(e.type)) return;
    // A WhatsApp turn sends several events at once: reload once after the burst.
    if (reloadTimer.current) clearTimeout(reloadTimer.current);
    reloadTimer.current = setTimeout(load, RELOAD_DEBOUNCE_MS);
  });

  const openCases = useMemo(
    () =>
      cases
        .filter((e) => e.status !== "closed")
        .sort((a, b) => Number(b.urgency === "HIGH") - Number(a.urgency === "HIGH")),
    [cases],
  );
  const openCallbacks = useMemo(() => callbacks.filter((c) => c.status === "open"), [callbacks]);
  const live = useMemo(() => calls.filter((c) => c.status === "live"), [calls]);
  const ended = useMemo(() => calls.filter((c) => c.status !== "live"), [calls]);
  const fresh = useArrivals([
    ...calls.map((c) => c.id),
    ...cases.map((e) => e.id),
    ...callbacks.map((c) => c.id),
    ...outbox.map((o) => o.id),
  ]);

  const today = new Date().toLocaleDateString("en-IN", {
    weekday: "long",
    day: "numeric",
    month: "long",
    timeZone: "Asia/Kolkata",
  });

  return (
    <div className="space-y-7">
      <div className="flex flex-wrap items-end justify-between gap-3">
        <div>
          <h1 className="text-2xl font-semibold tracking-tight">Front desk</h1>
          <p className="text-sm text-muted-foreground">
            {today} · every call and WhatsApp chat Anshin handled in the last 24 hours
          </p>
        </div>
        <LiveIndicator connected={connected} updatedAt={updatedAt} />
      </div>

      <KeyNotSetBanner keys={["LLM"]} />
      <DemoCodes />
      <div className="space-y-2">
        <Summary stats={stats} openCases={openCases.length} />
        <Handoffs stats={stats} />
      </div>

      <Section title="Needs you now" count={openCases.length + openCallbacks.length || undefined}>
        <NeedsYou cases={openCases} callbacks={openCallbacks} fresh={fresh} reload={load} />
      </Section>

      <Section title="On the line" count={live.length || undefined}>
        <OnTheLine calls={live} fresh={fresh} />
      </Section>

      <Section
        title="Today"
        action={
          <Segmented
            value={tab}
            onChange={setTab}
            options={[
              { value: "calls", label: `Calls · ${ended.length}` },
              { value: "messages", label: `Messages sent · ${outbox.length}` },
            ]}
          />
        }
      >
        {tab === "calls" ? (
          <TodayCalls calls={ended} fresh={fresh} />
        ) : (
          <OutboxList items={outbox} fresh={fresh} />
        )}
        <p className="text-xs text-muted-foreground">
          Rows marked <span className="rounded bg-muted px-1 py-0.5">Sample</span> are seeded so the
          demo is never empty. Everything else happened in this session.
        </p>
      </Section>
    </div>
  );
}
