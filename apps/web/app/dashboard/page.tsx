"use client";

import Link from "next/link";
import { useCallback, useEffect, useMemo, useRef, useState } from "react";
import { Activity, PhoneCall, PhoneIncoming, Stethoscope, Timer } from "lucide-react";
import { CallbackList } from "@/components/CallbackList";
import { KeyNotSetBanner } from "@/components/KeyNotSetBanner";
import { OutboxList } from "@/components/OutboxList";
import { UrgencyBadge } from "@/components/UrgencyBadge";
import { Badge } from "@/components/ui/badge";
import { Card, CardContent, CardHeader, CardTitle } from "@/components/ui/card";
import { api } from "@/lib/api";
import {
  isEvent,
  type CallbackTicket,
  type CallSummary,
  type EventType,
  type LiveEvent,
  type OutboxItem,
  type Stats,
} from "@/lib/types";
import { LANG_LABEL, clock, duration, stateLabel, timeAgo } from "@/lib/utils";
import { useLiveEvents } from "@/lib/ws";

const OUTCOME_VARIANT: Record<string, "success" | "destructive" | "warning" | "muted"> = {
  booked: "success",
  rescheduled: "success",
  escalated: "destructive",
  callback: "warning",
};

// Events after which stats, calls, callbacks and messages may have changed. A callback
// ticket has no event of its own: it is opened inside a tool call or a turn, so the
// turn's reply (voice or WhatsApp) is the signal.
const RELOAD_ON = new Set<EventType>([
  "call.started",
  "call.ended",
  "escalation.created",
  "tool.result",
  "turn.reply",
  "whatsapp.message",
  "outbox.sent",
]);
const RELOAD_DEBOUNCE_MS = 400;

function StatCard({
  icon: Icon,
  label,
  value,
  hint,
}: {
  icon: typeof Activity;
  label: string;
  value: string | number;
  hint?: string;
}) {
  return (
    <Card>
      <CardContent className="flex items-start gap-3 p-4">
        <div className="rounded-md bg-accent p-2 text-primary">
          <Icon className="h-4 w-4" />
        </div>
        <div>
          <p className="text-xs text-muted-foreground">{label}</p>
          <p className="text-2xl font-semibold tabular-nums">{value}</p>
          {hint && <p className="text-[11px] text-muted-foreground">{hint}</p>}
        </div>
      </CardContent>
    </Card>
  );
}

function eventLine(e: LiveEvent): string {
  const p = e.payload as Record<string, any>;
  switch (e.type) {
    case "turn.transcript":
      return `Caller: ${p.text}`;
    case "turn.reply":
      return `Anshin: ${p.text}${p.interrupted ? " [stopped]" : ""}`;
    case "tool.proposed":
      return `proposed ${p.tool}`;
    case "tool.result":
      return `${p.tool} ${p.ok ? "ok" : "failed"} (${p.ms} ms)${p.reason ? `: ${p.reason}` : ""}`;
    case "journey.state_changed":
      return `${p.from} → ${p.to}`;
    case "urgency.changed":
      return `urgency ${p.from} → ${p.to}: ${p.reason ?? ""}`;
    case "escalation.created":
      return `sent to ${p.target}: ${p.summary}`;
    case "whatsapp.message":
      return `WhatsApp ${p.direction}: ${p.body}`;
    case "outbox.sent":
      return `${p.channel} ${p.status}${p.fallback_of ? ` (fallback of ${p.fallback_of})` : ""}`;
    default:
      return e.type;
  }
}

export default function DashboardPage() {
  const [stats, setStats] = useState<Stats | null>(null);
  const [calls, setCalls] = useState<CallSummary[]>([]);
  const [callbacks, setCallbacks] = useState<CallbackTicket[]>([]);
  const [outbox, setOutbox] = useState<OutboxItem[]>([]);
  const reloadTimer = useRef<ReturnType<typeof setTimeout> | null>(null);

  const load = useCallback(() => {
    api
      .stats()
      .then(setStats)
      .catch(() => {});
    api
      .calls()
      .then(setCalls)
      .catch(() => {});
    api
      .callbacks()
      .then(setCallbacks)
      .catch(() => {});
    api
      .outbox()
      .then(setOutbox)
      .catch(() => {});
  }, []);
  useEffect(load, [load]);
  useEffect(
    () => () => {
      if (reloadTimer.current) clearTimeout(reloadTimer.current);
    },
    [],
  );

  const { events, connected } = useLiveEvents((e) => {
    if (e.replay || !RELOAD_ON.has(e.type)) return;
    // A WhatsApp turn sends several events at once: reload once after the burst.
    if (reloadTimer.current) clearTimeout(reloadTimer.current);
    reloadTimer.current = setTimeout(load, RELOAD_DEBOUNCE_MS);
  });

  const live = useMemo(() => calls.filter((c) => c.status === "live"), [calls]);
  const feed = useMemo(() => [...events].reverse().slice(0, 40), [events]);

  return (
    <div className="space-y-6">
      <div className="flex flex-wrap items-end justify-between gap-2">
        <div>
          <h1 className="text-xl font-semibold">Today at the front desk</h1>
          <p className="text-sm text-muted-foreground">
            Every call and WhatsApp conversation Anshin handles, live.
          </p>
        </div>
        <span className="inline-flex items-center gap-2 text-xs text-muted-foreground">
          <span
            className={`h-2 w-2 rounded-full ${connected ? "bg-success" : "bg-muted-foreground"}`}
          />
          {connected ? "Live updates on" : "Connecting to live updates…"}
        </span>
      </div>

      <KeyNotSetBanner keys={["LLM"]} />

      <div className="grid grid-cols-2 gap-3 lg:grid-cols-4">
        <StatCard
          icon={PhoneCall}
          label="Calls (last 24 h)"
          value={stats?.calls_today ?? "—"}
          hint={`${stats?.live_calls ?? 0} live now`}
        />
        <StatCard
          icon={Activity}
          label="Bookings"
          value={stats?.bookings_today ?? "—"}
          hint={`${stats?.open_callbacks ?? 0} callbacks open`}
        />
        <StatCard
          icon={Stethoscope}
          label="Sent to nurse"
          value={stats?.sent_to_nurse_today ?? "—"}
          hint={`${stats?.open_escalations ?? 0} waiting`}
        />
        <StatCard
          icon={Timer}
          label="Turn latency p95"
          value={stats?.p95_turn_ms != null ? `${(stats.p95_turn_ms / 1000).toFixed(2)} s` : "—"}
          hint={`budget ${(stats?.budget_ms ?? 1500) / 1000} s · p50 ${stats?.p50_turn_ms ?? "—"} ms`}
        />
      </div>

      <div className="grid gap-6 lg:grid-cols-3">
        <div className="space-y-6 lg:col-span-2">
          <Card>
            <CardHeader>
              <CardTitle className="flex items-center gap-2">
                <PhoneIncoming className="h-4 w-4 text-primary" /> Live calls
              </CardTitle>
            </CardHeader>
            <CardContent>
              {live.length === 0 ? (
                <p className="text-sm text-muted-foreground">
                  No live calls. Start one from{" "}
                  <Link className="text-primary underline" href="/call">
                    Call the hospital
                  </Link>
                  .
                </p>
              ) : (
                <ul className="divide-y divide-border">
                  {live.map((c) => (
                    <li key={c.id} className="flex items-center gap-3 py-2 text-sm">
                      <span className="h-2 w-2 animate-pulse rounded-full bg-destructive" />
                      <Link
                        href={`/dashboard/calls/${c.id}`}
                        className="font-medium hover:underline"
                      >
                        {c.patient_masked}
                      </Link>
                      <span className="text-muted-foreground">{stateLabel(c.state)}</span>
                      <span className="ml-auto">
                        <UrgencyBadge urgency={c.urgency} />
                      </span>
                    </li>
                  ))}
                </ul>
              )}
            </CardContent>
          </Card>

          <div className="grid gap-6 md:grid-cols-2">
            <CallbackList items={callbacks} />
            <OutboxList items={outbox} />
          </div>

          <Card>
            <CardHeader>
              <CardTitle>Recent calls</CardTitle>
            </CardHeader>
            <CardContent className="overflow-x-auto p-0">
              <table className="w-full text-sm">
                <thead className="text-left text-xs text-muted-foreground">
                  <tr className="border-b border-border">
                    <th className="px-4 py-2 font-medium">Time</th>
                    <th className="px-4 py-2 font-medium">Patient</th>
                    <th className="px-4 py-2 font-medium">Language</th>
                    <th className="px-4 py-2 font-medium">Journey state</th>
                    <th className="px-4 py-2 font-medium">Urgency</th>
                    <th className="px-4 py-2 font-medium">Outcome</th>
                    <th className="px-4 py-2 text-right font-medium">Length</th>
                  </tr>
                </thead>
                <tbody>
                  {calls.map((c) => (
                    <tr
                      key={c.id}
                      className="border-b border-border last:border-0 hover:bg-muted/50"
                    >
                      <td className="whitespace-nowrap px-4 py-2">
                        <Link href={`/dashboard/calls/${c.id}`} className="block">
                          {clock(c.started_at)}
                          <span className="block text-[11px] text-muted-foreground">
                            {timeAgo(c.started_at)}
                          </span>
                        </Link>
                      </td>
                      <td className="px-4 py-2">
                        <Link
                          href={`/dashboard/calls/${c.id}`}
                          className="font-medium hover:underline"
                        >
                          {c.patient_masked}
                        </Link>
                        {c.caller_relation && c.caller_relation !== "self" && (
                          <span className="block text-[11px] text-muted-foreground">
                            called by {c.caller_relation}
                          </span>
                        )}
                      </td>
                      <td className="px-4 py-2">{LANG_LABEL[c.lang] ?? c.lang}</td>
                      <td className="px-4 py-2">{stateLabel(c.state)}</td>
                      <td className="px-4 py-2">
                        <UrgencyBadge urgency={c.urgency} />
                      </td>
                      <td className="px-4 py-2">
                        {c.outcome ? (
                          <Badge variant={OUTCOME_VARIANT[c.outcome] ?? "muted"}>{c.outcome}</Badge>
                        ) : (
                          <Badge variant="destructive">live</Badge>
                        )}
                      </td>
                      <td className="px-4 py-2 text-right font-mono tabular-nums">
                        {duration(c.duration_s)}
                      </td>
                    </tr>
                  ))}
                  {calls.length === 0 && (
                    <tr>
                      <td colSpan={7} className="px-4 py-6 text-center text-muted-foreground">
                        No calls yet.
                      </td>
                    </tr>
                  )}
                </tbody>
              </table>
            </CardContent>
          </Card>
        </div>

        <Card className="lg:row-span-2">
          <CardHeader>
            <CardTitle>Live event feed</CardTitle>
          </CardHeader>
          <CardContent>
            <ol className="max-h-[560px] space-y-2 overflow-y-auto pr-1 text-xs">
              {feed.map((e, i) => (
                <li
                  key={`${e.journey_id}-${e.seq}-${i}`}
                  className="rounded-md border border-border p-2"
                >
                  <div className="mb-0.5 flex items-center gap-2 text-[11px] text-muted-foreground">
                    <span className="font-mono">{e.type}</span>
                    {isEvent(e, "outbox.sent") && e.payload.fallback_of && (
                      <Badge variant="warning">SMS fallback</Badge>
                    )}
                    <span className="ml-auto">{clock(e.ts)}</span>
                  </div>
                  <p className="line-clamp-3">{eventLine(e)}</p>
                </li>
              ))}
              {feed.length === 0 && <li className="text-muted-foreground">Waiting for events…</li>}
            </ol>
          </CardContent>
        </Card>
      </div>
    </div>
  );
}
