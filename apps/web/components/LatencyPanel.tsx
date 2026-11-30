"use client";

import Link from "next/link";
import { useEffect, useState } from "react";
import { LatencyBar, LatencyLegend, STAGES } from "@/components/LatencyBar";
import { Card, CardContent, CardDescription, CardHeader, CardTitle } from "@/components/ui/card";
import { api } from "@/lib/api";
import type { LatencyResponse } from "@/lib/types";
import { cn } from "@/lib/utils";
import { useLiveEvents } from "@/lib/ws";

/** J2.2: per-stage bars against the 1.5 s budget, plus p50/p95 across turns (dev view). */
export function LatencyPanel() {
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
  const over = d?.p95_ms != null && d.p95_ms > d.budget_ms;

  return (
    <div className="space-y-5">
      <p className="text-sm text-muted-foreground">
        Measured from the moment the caller stops speaking to the first sound of the reply. Target
        about {(d?.target_ms ?? 1100) / 1000} s, at most {(d?.budget_ms ?? 1500) / 1000} s on 95% of
        turns. Speech runs on the CPU in this demo, so we show the real numbers, including the turns
        that miss.
      </p>
      <div className="grid grid-cols-3 divide-x divide-border overflow-hidden rounded-xl border border-border bg-card">
        {[
          ["Median (p50)", d?.p50_ms != null ? `${d.p50_ms} ms` : "—", false],
          ["p95", d?.p95_ms != null ? `${d.p95_ms} ms` : "—", over],
          ["Within 1.5 s", d?.within_budget_pct != null ? `${d.within_budget_pct}%` : "—", false],
        ].map(([k, v, bad]) => (
          <div key={String(k)} className="px-5 py-3.5">
            <p className="text-[13px] text-muted-foreground">{k}</p>
            <p className={cn("text-2xl font-semibold tabular-nums", bad && "text-destructive")}>
              {v}
            </p>
          </div>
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
          <CardDescription>
            <LatencyLegend />
          </CardDescription>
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
          {d && d.turns.length === 0 && (
            <p className="text-sm text-muted-foreground">No turns measured yet. Make a call.</p>
          )}
        </CardContent>
      </Card>
    </div>
  );
}
