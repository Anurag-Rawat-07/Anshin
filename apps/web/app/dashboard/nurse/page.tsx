"use client";

import dynamic from "next/dynamic";
import Link from "next/link";
import { useCallback, useEffect, useState } from "react";
import { CheckCircle2, Headphones, Siren } from "lucide-react";
import { UrgencyBadge } from "@/components/UrgencyBadge";
import { Badge } from "@/components/ui/badge";
import { Button } from "@/components/ui/button";
import { Card, CardContent, CardHeader, CardTitle } from "@/components/ui/card";
import { LIVEKIT_URL, api } from "@/lib/api";
import type { Escalation, ResolveMode, StaffJoinResponse } from "@/lib/types";
import { LANG_LABEL, timeAgo } from "@/lib/utils";
import { useLiveEvents } from "@/lib/ws";

// livekit-client touches browser APIs; load it on the client only.
const StaffCallRoom = dynamic(() => import("@/components/StaffCallRoom"), { ssr: false });

const STATUS_VARIANT: Record<Escalation["status"], "destructive" | "warning" | "muted"> = {
  open: "destructive",
  accepted: "warning",
  closed: "muted",
};

function EscalationCard({ e, onChange }: { e: Escalation; onChange: () => void }) {
  const [joined, setJoined] = useState<StaffJoinResponse | null>(null);
  const [resume, setResume] = useState<ResolveMode>("previous");
  const [msg, setMsg] = useState<string | null>(null);
  const [busy, setBusy] = useState(false);

  const act = async (fn: () => Promise<unknown>) => {
    setBusy(true);
    setMsg(null);
    try {
      await fn();
    } catch (err) {
      setMsg(String(err).replace(/^Error: \d+ /, ""));
    } finally {
      setBusy(false);
      onChange();
    }
  };

  const join = () => act(async () => setJoined(await api.joinEscalation(e.id)));
  const accept = () => act(() => api.acceptEscalation(e.id));
  const resolve = () =>
    act(async () => {
      const r = await api.resolveEscalation(e.id, resume);
      setJoined(null);
      setMsg(`Resolved: ${r.result}`);
    });

  return (
    <Card className={e.status === "open" ? "border-destructive/40" : "opacity-90"}>
      <CardHeader className="flex-row items-center gap-2">
        <Siren
          className={`h-4 w-4 ${e.status === "open" ? "text-destructive" : "text-muted-foreground"}`}
        />
        <CardTitle>{e.summary.patient_label ?? e.journey_id}</CardTitle>
        <UrgencyBadge urgency={e.urgency} />
        <Badge variant="outline">{e.target === "duty_nurse" ? "duty nurse" : "front desk"}</Badge>
        <Badge variant={STATUS_VARIANT[e.status]} className="ml-auto">
          {e.status === "closed" ? "resolved" : e.status}
        </Badge>
      </CardHeader>
      <CardContent className="space-y-3 text-sm">
        <p className="font-medium">{e.summary.reason ?? e.reason}</p>
        {e.summary.what_was_happening && (
          <p className="text-muted-foreground">Anshin was {e.summary.what_was_happening}.</p>
        )}
        {e.summary.last_utterances && e.summary.last_utterances.length > 0 && (
          <blockquote className="space-y-1 border-l-2 border-border pl-3 text-xs text-muted-foreground">
            {e.summary.last_utterances.map((u, i) => (
              <p key={i}>“{u}”</p>
            ))}
          </blockquote>
        )}
        <div className="flex flex-wrap items-center gap-2 text-xs text-muted-foreground">
          <span>{timeAgo(e.created_at)}</span>
          {e.summary.lang && <span>· {LANG_LABEL[e.summary.lang] ?? e.summary.lang}</span>}
          {e.summary.caller_relation && <span>· caller: {e.summary.caller_relation}</span>}
          {e.accepted_by && <span>· taken by {e.accepted_by}</span>}
        </div>

        {joined && (
          <StaffCallRoom
            token={joined.token}
            serverUrl={LIVEKIT_URL}
            onLeave={() => setJoined(null)}
          />
        )}

        {e.status !== "closed" && (
          <div className="flex flex-wrap items-center gap-2">
            {e.call_id && !joined && (
              <Button size="sm" variant="destructive" onClick={join} disabled={busy}>
                <Headphones className="h-4 w-4" /> Join call
              </Button>
            )}
            {e.status === "open" && (
              <Button size="sm" variant="outline" onClick={accept} disabled={busy}>
                Accept
              </Button>
            )}
            {e.call_id && (
              <Button asChild variant="ghost" size="sm">
                <Link href={`/dashboard/calls/${e.call_id}`}>Full transcript</Link>
              </Button>
            )}
            <div className="ml-auto flex items-center gap-2">
              <select
                value={resume}
                onChange={(ev) => setResume(ev.target.value as ResolveMode)}
                className="rounded-md border border-border bg-card px-2 py-1 text-xs"
                aria-label="After resolving"
              >
                <option value="previous">Resume where Anshin stopped</option>
                <option value="close">Close the journey</option>
              </select>
              <Button size="sm" onClick={resolve} disabled={busy}>
                <CheckCircle2 className="h-4 w-4" /> Mark resolved
              </Button>
            </div>
          </div>
        )}
        {msg && <p className="text-xs text-muted-foreground">{msg}</p>}
      </CardContent>
    </Card>
  );
}

export default function NurseQueuePage() {
  const [items, setItems] = useState<Escalation[]>([]);
  const load = useCallback(
    () =>
      api
        .nurseQueue()
        .then(setItems)
        .catch(() => {}),
    [],
  );
  useEffect(() => {
    load();
  }, [load]);
  useLiveEvents((e) => {
    if (e.type === "escalation.created" && !e.replay) load();
  });

  const open = items.filter((e) => e.status !== "closed");
  const done = items.filter((e) => e.status === "closed");

  return (
    <div className="space-y-4">
      <div>
        <h1 className="text-xl font-semibold">Duty nurse queue</h1>
        <p className="text-sm text-muted-foreground">
          Calls Anshin stopped and handed over. People confirm: only staff resolve an escalation,
          and every action is logged. When you join a live call, Anshin goes silent.
        </p>
      </div>
      {open.length === 0 && <p className="text-sm text-muted-foreground">Nothing waiting.</p>}
      <div className="grid gap-4 md:grid-cols-2">
        {open.map((e) => (
          <EscalationCard key={e.id} e={e} onChange={load} />
        ))}
      </div>
      {done.length > 0 && (
        <>
          <h2 className="pt-2 text-sm font-medium text-muted-foreground">Resolved</h2>
          <div className="grid gap-4 md:grid-cols-2">
            {done.map((e) => (
              <EscalationCard key={e.id} e={e} onChange={load} />
            ))}
          </div>
        </>
      )}
    </div>
  );
}
