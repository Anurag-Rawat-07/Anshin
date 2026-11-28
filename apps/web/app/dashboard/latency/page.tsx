"use client";

import Link from "next/link";
import { useEffect, useState } from "react";
import { LatencyBar, LatencyLegend, STAGES } from "@/components/LatencyBar";
import { Card, CardContent, CardHeader, CardTitle } from "@/components/ui/card";
import { api } from "@/lib/api";
import type { LatencyResponse } from "@/lib/types";
import { useLiveEvents } from "@/lib/ws";

export default function LatencyPage() {
  const [d, setD] = useState<LatencyResponse | null>(null);
  const load = () =>
    api
      .latency()
      .then(setD)
      .catch(() => {});
  useEffect(() => {
    load();
  }, []);
  useLiveEvents((e) => {
    if (e.type === "stage.timing" && !e.replay) load();
  });

  const avg = (key: (typeof STAGES)[number]["key"]) => {
    const vals = (d?.turns ?? []).map((t) => t[key]).filter((v): v is number => v != null);
    return vals.length ? Math.round(vals.reduce((a, b) => a + b, 0) / vals.length) : null;
  };

  return (
    <div className="space-y-6">
      <div>
        <h1 className="text-xl font-semibold">Latency budget</h1>
        <p className="text-sm text-muted-foreground">
          Target ~{(d?.target_ms ?? 1100) / 1000} s, max {(d?.budget_ms ?? 1500) / 1000} s on 95% of
          turns. Measured from when the caller stops speaking to the first audio of the reply.
        </p>
      </div>
      <div className="grid grid-cols-3 gap-3">
        {[
          ["p50", d?.p50_ms != null ? `${d.p50_ms} ms` : "—"],
          ["p95", d?.p95_ms != null ? `${d.p95_ms} ms` : "—"],
          ["within 1.5 s", d?.within_budget_pct != null ? `${d.within_budget_pct}%` : "—"],
        ].map(([k, v]) => (
          <Card key={k}>
            <CardContent className="p-4">
              <p className="text-xs text-muted-foreground">{k}</p>
              <p
                className={`text-2xl font-semibold tabular-nums ${
                  k === "p95" && d?.p95_ms != null && d.p95_ms > d.budget_ms
                    ? "text-destructive"
                    : ""
                }`}
              >
                {v}
              </p>
            </CardContent>
          </Card>
        ))}
      </div>
      <Card>
        <CardHeader>
          <CardTitle>Average per stage</CardTitle>
        </CardHeader>
        <CardContent className="grid grid-cols-2 gap-3 text-sm sm:grid-cols-5">
          {STAGES.map((s) => (
            <div key={s.key} className="flex items-center gap-2">
              <span className={`h-3 w-3 rounded-sm ${s.color}`} />
              <span className="text-muted-foreground">{s.label}</span>
              <span className="ml-auto font-mono tabular-nums">{avg(s.key) ?? "—"} ms</span>
            </div>
          ))}
        </CardContent>
      </Card>
      <Card>
        <CardHeader>
          <CardTitle>Every turn</CardTitle>
          <LatencyLegend />
        </CardHeader>
        <CardContent className="space-y-2">
          {(d?.turns ?? []).map((t) => (
            <div key={`${t.call_id}-${t.turn}`} className="flex items-center gap-3">
              <Link
                href={`/dashboard/calls/${t.call_id}`}
                className="w-48 truncate font-mono text-[11px] text-muted-foreground hover:text-foreground"
              >
                {t.call_id} #{t.turn}
              </Link>
              <div className="flex-1">
                <LatencyBar t={t} />
              </div>
            </div>
          ))}
        </CardContent>
      </Card>
    </div>
  );
}
