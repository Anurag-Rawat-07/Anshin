"use client";

import { useMemo, useState } from "react";
import { Badge } from "@/components/ui/badge";
import { Button } from "@/components/ui/button";
import { Card, CardContent, CardDescription, CardHeader, CardTitle } from "@/components/ui/card";
import { api } from "@/lib/api";
import { isEvent, type LiveEvent } from "@/lib/types";
import { clock } from "@/lib/utils";
import { useLiveEvents } from "@/lib/ws";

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
      return `${p.tool} ${p.ok ? "ok" : "refused"} (${p.ms} ms)${p.reason ? `: ${p.reason}` : ""}`;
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
    case "stage.timing":
      return `turn ${p.turn}: ${p.total_ms} ms (budget ${p.budget_ms})`;
    default:
      return e.type;
  }
}

/** Every event on /ws/dashboard as it arrives, plus the seeded-event replayer. */
export function EventLog() {
  const { events, connected } = useLiveEvents();
  const feed = useMemo(() => [...events].reverse().slice(0, 80), [events]);
  const [replay, setReplay] = useState<string | null>(null);

  const startReplay = async () => {
    try {
      const r = await api.devReplay(4);
      setReplay(`Replaying ${r.events} seeded events over about ${Math.round(r.duration_s)} s`);
    } catch (e) {
      setReplay(`Replay failed: ${String(e)}`);
    }
  };

  return (
    <div className="space-y-5">
      <Card>
        <CardHeader>
          <CardTitle>Event replayer</CardTitle>
          <CardDescription>
            Re-broadcasts the seeded demo journeys on <code>/ws/dashboard</code> at 4× speed. Open
            the front desk in another tab to watch it move. Nothing is written to the database.
          </CardDescription>
        </CardHeader>
        <CardContent className="flex items-center gap-4">
          <Button onClick={startReplay}>Replay demo events</Button>
          {replay && <span className="text-sm text-muted-foreground">{replay}</span>}
        </CardContent>
      </Card>
      <Card>
        <CardHeader className="flex-row items-center justify-between">
          <CardTitle>Live event log</CardTitle>
          <span className="text-xs text-muted-foreground">
            {connected ? "connected" : "connecting…"} · {events.length} since this page opened
          </span>
        </CardHeader>
        <CardContent>
          <ol className="max-h-[560px] space-y-1.5 overflow-y-auto pr-1 text-xs">
            {feed.map((e, i) => (
              <li
                key={`${e.journey_id}-${e.seq}-${i}`}
                className="rounded-lg border border-border px-2.5 py-1.5"
              >
                <div className="mb-0.5 flex items-center gap-2 text-[11px] text-muted-foreground">
                  <span className="font-mono">{e.type}</span>
                  {e.replay && <Badge variant="muted">replay</Badge>}
                  {isEvent(e, "outbox.sent") && e.payload.fallback_of && (
                    <Badge variant="warning">SMS fallback</Badge>
                  )}
                  <span className="ml-auto">{clock(e.ts)}</span>
                </div>
                <p className="line-clamp-3">{eventLine(e)}</p>
              </li>
            ))}
            {feed.length === 0 && (
              <li className="text-muted-foreground">
                Waiting for events. Make a call or send a WhatsApp message.
              </li>
            )}
          </ol>
        </CardContent>
      </Card>
    </div>
  );
}
