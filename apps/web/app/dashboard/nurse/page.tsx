"use client";

import Link from "next/link";
import { useCallback, useEffect, useState } from "react";
import { Siren } from "lucide-react";
import { UrgencyBadge } from "@/components/UrgencyBadge";
import { Badge } from "@/components/ui/badge";
import { Button } from "@/components/ui/button";
import { Card, CardContent, CardHeader, CardTitle } from "@/components/ui/card";
import { api } from "@/lib/api";
import type { Escalation } from "@/lib/types";
import { LANG_LABEL, timeAgo } from "@/lib/utils";
import { useLiveEvents } from "@/lib/ws";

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

  const accept = async (id: string) => {
    await api.acceptEscalation(id);
    load();
  };

  return (
    <div className="space-y-4">
      <div>
        <h1 className="text-xl font-semibold">Duty nurse queue</h1>
        <p className="text-sm text-muted-foreground">
          Calls Anshin stopped and handed over. People confirm: accepting is logged.
        </p>
      </div>
      {items.length === 0 && <p className="text-sm text-muted-foreground">Nothing waiting.</p>}
      <div className="grid gap-4 md:grid-cols-2">
        {items.map((e) => (
          <Card key={e.id} className={e.status === "open" ? "border-destructive/40" : "opacity-75"}>
            <CardHeader className="flex-row items-center gap-2">
              <Siren
                className={`h-4 w-4 ${e.status === "open" ? "text-destructive" : "text-muted-foreground"}`}
              />
              <CardTitle>{e.summary.patient_label ?? e.journey_id}</CardTitle>
              <UrgencyBadge urgency={e.urgency} />
              <Badge variant={e.status === "open" ? "destructive" : "muted"} className="ml-auto">
                {e.status}
              </Badge>
            </CardHeader>
            <CardContent className="space-y-3 text-sm">
              <p className="font-medium">{e.summary.reason ?? e.reason}</p>
              {e.summary.what_was_happening && (
                <p className="text-muted-foreground">{e.summary.what_was_happening}</p>
              )}
              {e.summary.last_utterances && (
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
                <div className="ml-auto flex gap-2">
                  {e.call_id && (
                    <Button asChild variant="outline" size="sm">
                      <Link href={`/dashboard/calls/${e.call_id}`}>Open call</Link>
                    </Button>
                  )}
                  {e.status === "open" ? (
                    <Button size="sm" variant="destructive" onClick={() => accept(e.id)}>
                      Accept
                    </Button>
                  ) : (
                    <span>accepted by {e.accepted_by}</span>
                  )}
                </div>
              </div>
            </CardContent>
          </Card>
        ))}
      </div>
    </div>
  );
}
