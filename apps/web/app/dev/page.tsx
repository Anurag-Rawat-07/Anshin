"use client";

import { useEffect, useState } from "react";
import { EventLog } from "@/components/EventLog";
import { JourneyFollowups } from "@/components/JourneyFollowups";
import { KeyNotSetBanner } from "@/components/KeyNotSetBanner";
import { useStatus } from "@/components/StatusProvider";
import { Badge } from "@/components/ui/badge";
import { Card, CardContent, CardDescription, CardHeader, CardTitle } from "@/components/ui/card";
import { Segmented } from "@/components/ui/card";
import { Switch } from "@/components/ui/switch";
import { api } from "@/lib/api";
import type { ChaosResponse } from "@/lib/types";
import { cn } from "@/lib/utils";

const TABS = [
  { value: "failures", label: "Failure drills" },
  { value: "followups", label: "Follow-ups" },
  { value: "events", label: "Event log" },
  { value: "system", label: "Keys & services" },
] as const;
type Tab = (typeof TABS)[number]["value"];

/** What the caller sees or hears while each failure is switched on. */
const WHAT_ANSHIN_DOES: Record<string, string> = {
  stt: "Tries the backup speech model, then asks the caller to use the keypad (“Press 1 if Friday at 11 works”).",
  llm: "Says “One moment please”, tries once more, then promises a call back from the front desk.",
  booking:
    "Keeps the details, opens a callback ticket and never says “booked” (“The front desk will call you back within the hour”).",
  whatsapp: "Sends the same update by SMS instead, once.",
  safety_classifier: "Falls back to keyword rules alone, and hands over to a person sooner.",
};

function Failures() {
  const { refresh } = useStatus();
  const [chaos, setChaos] = useState<ChaosResponse | null>(null);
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
  return (
    <Card>
      <CardHeader>
        <CardTitle>When a service fails, the call keeps going</CardTitle>
        <CardDescription>
          Switch a failure on, then make a call or send a WhatsApp message to see what the patient
          gets. Switch it off again afterwards. Flags are Redis keys (
          <code className="whitespace-nowrap">anshin:chaos:&lt;flag&gt;</code>).
        </CardDescription>
      </CardHeader>
      <CardContent className="divide-y divide-border">
        {chaos &&
          Object.entries(chaos.info).map(([flag, info]) => (
            <div key={flag} className="flex items-center gap-4 py-3">
              <Switch
                checked={chaos.flags[flag]}
                onChange={(v) => flip(flag, v)}
                tone="destructive"
                label={info}
              />
              <div className="flex-1">
                <p className="text-sm font-medium">
                  {info} {chaos.flags[flag] && <Badge variant="destructive">failing now</Badge>}
                </p>
                <p className="text-sm text-muted-foreground">{WHAT_ANSHIN_DOES[flag]}</p>
              </div>
              <code className="text-xs">{flag}</code>
            </div>
          ))}
      </CardContent>
    </Card>
  );
}

function System() {
  const { status } = useStatus();
  return (
    <div className="space-y-5">
      <KeyNotSetBanner keys={["LLM", "WHATSAPP", "SARVAM", "PII"]} />
      <div className="grid gap-5 md:grid-cols-2">
        <Card>
          <CardHeader>
            <CardTitle>Keys</CardTitle>
            <CardDescription>A missing key turns a feature off, never the app.</CardDescription>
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
            {status && (
              <p className="text-xs text-muted-foreground">
                Replies come from{" "}
                {status.llm.demo_script
                  ? "the demo script (no LLM key)"
                  : `${status.llm.provider} / ${status.llm.model}`}
                .
              </p>
            )}
          </CardContent>
        </Card>
        <Card>
          <CardHeader>
            <CardTitle>Services</CardTitle>
            <CardDescription>Health as the API sees it, every 10 s.</CardDescription>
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
                          : ["idle", "loading", "listen_only", "demo_script"].includes(s)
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

export default function DevPage() {
  const [tab, setTab] = useState<Tab>("failures");
  useEffect(() => {
    const t = new URLSearchParams(window.location.search).get("tab");
    if (TABS.some((x) => x.value === t)) setTab(t as Tab);
  }, []);
  const choose = (t: Tab) => {
    setTab(t);
    window.history.replaceState(null, "", `?tab=${t}`);
  };

  return (
    <div className="space-y-5">
      <div>
        <h1 className="text-2xl font-semibold tracking-tight">Dev</h1>
        <p className="text-sm text-muted-foreground">
          The engine room: break things on purpose, run the scheduled follow-ups now, and watch
          every event as it happens.
        </p>
      </div>
      <Segmented value={tab} onChange={choose} options={[...TABS]} className="flex-wrap" />
      {tab === "failures" && <Failures />}
      {tab === "followups" && <JourneyFollowups />}
      {tab === "events" && <EventLog />}
      {tab === "system" && <System />}
    </div>
  );
}
