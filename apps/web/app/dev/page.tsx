"use client";

import { useEffect, useState } from "react";
import { JourneyFollowups } from "@/components/JourneyFollowups";
import { KeyNotSetBanner } from "@/components/KeyNotSetBanner";
import { useStatus } from "@/components/StatusProvider";
import { Badge } from "@/components/ui/badge";
import { Button } from "@/components/ui/button";
import { Card, CardContent, CardDescription, CardHeader, CardTitle } from "@/components/ui/card";
import { api } from "@/lib/api";
import type { ChaosResponse } from "@/lib/types";
import { cn } from "@/lib/utils";

const WHAT_ANSHIN_DOES: Record<string, string> = {
  stt: "Switch to fallback STT, then offer keypad (“Press 1 if Friday at 11 works”).",
  llm: "Short holding line, one retry, then create a callback.",
  booking:
    "Keep details, create callback, never confirm (“The front desk will call you back within the hour”).",
  whatsapp: "Send the same update by SMS (mock).",
  safety_classifier: "Keyword rules alone, with a lower bar to escalate.",
};

function Toggle({ on, onChange }: { on: boolean; onChange: (v: boolean) => void }) {
  return (
    <button
      role="switch"
      aria-checked={on}
      onClick={() => onChange(!on)}
      className={cn(
        "relative h-6 w-11 shrink-0 rounded-full transition-colors",
        on ? "bg-destructive" : "bg-muted-foreground/30",
      )}
    >
      <span
        className={cn(
          "absolute top-0.5 h-5 w-5 rounded-full bg-white shadow transition-transform",
          on ? "translate-x-5" : "translate-x-0.5",
        )}
      />
    </button>
  );
}

export default function DevPage() {
  const { status, refresh } = useStatus();
  const [chaos, setChaos] = useState<ChaosResponse | null>(null);
  const [replay, setReplay] = useState<string | null>(null);

  useEffect(() => {
    api
      .chaos()
      .then(setChaos)
      .catch(() => {});
  }, []);

  const flip = async (flag: string, enabled: boolean) => {
    const r = await api.setChaos(flag, enabled);
    setChaos((c) => (c ? { ...c, flags: r.flags } : c));
    refresh();
  };

  const startReplay = async () => {
    try {
      const r = await api.devReplay(4);
      setReplay(`Replaying ${r.events} seeded events over ~${Math.round(r.duration_s)} s`);
    } catch (e) {
      setReplay(`Replay failed: ${String(e)}`);
    }
  };

  return (
    <div className="space-y-6">
      <div>
        <h1 className="text-xl font-semibold">Dev / Failure toggles</h1>
        <p className="text-sm text-muted-foreground">
          Flip a failure on to demo that row of the failure table live. Flags are Redis keys (
          <code>anshin:chaos:&lt;flag&gt;</code>) read by <code>anshin_core.resilience.chaos</code>.
        </p>
      </div>

      <Card>
        <CardHeader>
          <CardTitle>When a service fails, the call keeps going</CardTitle>
        </CardHeader>
        <CardContent className="divide-y divide-border">
          {chaos &&
            Object.entries(chaos.info).map(([flag, info]) => (
              <div key={flag} className="flex items-center gap-4 py-3">
                <Toggle on={chaos.flags[flag]} onChange={(v) => flip(flag, v)} />
                <div className="flex-1">
                  <p className="text-sm font-medium">
                    {info} {chaos.flags[flag] && <Badge variant="destructive">failing</Badge>}
                  </p>
                  <p className="text-xs text-muted-foreground">→ {WHAT_ANSHIN_DOES[flag]}</p>
                </div>
                <code className="text-xs">{flag}</code>
              </div>
            ))}
        </CardContent>
      </Card>

      <JourneyFollowups />

      <Card>
        <CardHeader>
          <CardTitle>Event replayer</CardTitle>
          <CardDescription>
            Re-broadcasts the seeded demo journeys on <code>/ws/dashboard</code> (4× speed). Open
            the dashboard in another tab to watch it update. Nothing is written to the database.
          </CardDescription>
        </CardHeader>
        <CardContent className="flex items-center gap-4">
          <Button onClick={startReplay}>Replay demo events</Button>
          {replay && <span className="text-sm text-muted-foreground">{replay}</span>}
        </CardContent>
      </Card>

      <div className="grid gap-6 md:grid-cols-2">
        <Card>
          <CardHeader>
            <CardTitle>Keys</CardTitle>
            <CardDescription>Missing keys disable a feature, never the app.</CardDescription>
          </CardHeader>
          <CardContent className="space-y-3">
            {status &&
              Object.values(status.keys).map((k) => (
                <div key={k.name} className="flex items-center gap-3 text-sm">
                  <Badge variant={k.set ? "success" : "warning"}>{k.set ? "set" : "not set"}</Badge>
                  <span className="font-medium">{k.name}</span>
                  <code className="ml-auto text-xs">{k.env.join(" + ")}</code>
                </div>
              ))}
            <KeyNotSetBanner keys={["LLM", "WHATSAPP"]} />
          </CardContent>
        </Card>
        <Card>
          <CardHeader>
            <CardTitle>Services</CardTitle>
            <CardDescription>
              LLM: {status?.llm.provider} / {status?.llm.model}
            </CardDescription>
          </CardHeader>
          <CardContent className="space-y-2 text-sm">
            {status &&
              Object.entries(status.services).map(([name, v]) => {
                const s = typeof v === "string" ? v : v.status;
                const ok = s === "ok" || s === "ready";
                return (
                  <div key={name} className="flex items-center gap-3">
                    <span
                      className={cn(
                        "h-2 w-2 rounded-full",
                        ok
                          ? "bg-success"
                          : ["idle", "loading", "listen_only"].includes(s)
                            ? "bg-warning"
                            : "bg-destructive",
                      )}
                    />
                    <span className="font-medium">{name}</span>
                    <span className="ml-auto text-xs text-muted-foreground">
                      {s}
                      {typeof v !== "string" && "missing_keys" in v && v.missing_keys?.length
                        ? ` (key not set: ${v.missing_keys.join(", ")})`
                        : ""}
                    </span>
                  </div>
                );
              })}
          </CardContent>
        </Card>
      </div>
    </div>
  );
}
