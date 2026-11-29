"use client";

import dynamic from "next/dynamic";
import Link from "next/link";
import { useParams } from "next/navigation";
import { useCallback, useEffect, useState } from "react";
import { ArrowLeft, Headphones } from "lucide-react";
import { JourneyStepper } from "@/components/JourneyStepper";
import { LatencyBar, LatencyLegend } from "@/components/LatencyBar";
import { MaskedField } from "@/components/MaskedField";
import { ToolLog } from "@/components/ToolLog";
import { UrgencyBadge } from "@/components/UrgencyBadge";
import { VisitNotesForm } from "@/components/VisitNotesForm";
import { Badge } from "@/components/ui/badge";
import { Button } from "@/components/ui/button";
import { Card, CardContent, CardDescription, CardHeader, CardTitle } from "@/components/ui/card";
import { LIVEKIT_URL, api } from "@/lib/api";
import type { CallDetail, JourneyState, StaffJoinResponse } from "@/lib/types";
import { LANG_LABEL, clock, cn, duration } from "@/lib/utils";
import { useLiveEvents } from "@/lib/ws";

/** After the booking is confirmed, the doctor can write visit notes (A5.1). */
const NOTES_STATES: JourneyState[] = ["REMIND_RESCHEDULE", "QUEUE_VISIT_DAY", "FOLLOW_UP"];

const StaffCallRoom = dynamic(() => import("@/components/StaffCallRoom"), { ssr: false });

export default function CallDetailPage() {
  const { id } = useParams<{ id: string }>();
  const [d, setD] = useState<CallDetail | null>(null);
  const [err, setErr] = useState<string | null>(null);
  const [showEn, setShowEn] = useState(true);
  const [joined, setJoined] = useState<StaffJoinResponse | null>(null);
  const [joinErr, setJoinErr] = useState<string | null>(null);

  const load = useCallback(
    () =>
      api
        .call(id)
        .then(setD)
        .catch((e) => setErr(String(e))),
    [id],
  );
  useEffect(() => {
    load();
  }, [load]);
  useLiveEvents((e) => {
    if (e.call_id === id && !e.replay) load();
  });

  if (err) return <p className="text-sm text-destructive">Could not load call: {err}</p>;
  if (!d) return <p className="text-sm text-muted-foreground">Loading…</p>;

  const escalatedFrom = [...d.events]
    .reverse()
    .find((e) => e.type === "journey.state_changed" && e.payload.to === "ESCALATED")?.payload
    .from as JourneyState | undefined;
  const urgencyEvents = d.events.filter((e) => e.type === "urgency.changed");

  return (
    <div className="space-y-6">
      <div className="flex flex-wrap items-center gap-3">
        <Link href="/dashboard" className="text-muted-foreground hover:text-foreground">
          <ArrowLeft className="h-4 w-4" />
        </Link>
        <h1 className="text-xl font-semibold">{d.patient?.name_masked ?? "Unknown caller"}</h1>
        <UrgencyBadge urgency={d.journey?.urgency} />
        <Badge variant="muted">{LANG_LABEL[d.call.lang] ?? d.call.lang}</Badge>
        <Badge variant={d.call.status === "live" ? "destructive" : "outline"}>
          {d.call.status === "live" ? "live" : (d.call.outcome ?? "ended")}
        </Badge>
        <span className="text-sm text-muted-foreground">
          {clock(d.call.started_at)} · {duration(d.call.duration_s)}
        </span>
        <div className="ml-auto">
          <Button
            variant="outline"
            size="sm"
            disabled={d.call.status !== "live" || !d.escalation || !!joined}
            title={
              d.call.status !== "live"
                ? "Call has ended"
                : d.escalation
                  ? "Join the call (Anshin goes silent)"
                  : "Only escalated calls can be joined"
            }
            onClick={async () => {
              if (!d.escalation) return;
              setJoinErr(null);
              try {
                setJoined(await api.joinEscalation(d.escalation.id));
              } catch (e) {
                setJoinErr(String(e));
              }
            }}
          >
            <Headphones className="h-4 w-4" /> Join call
          </Button>
        </div>
      </div>
      {joined && (
        <StaffCallRoom
          token={joined.token}
          serverUrl={LIVEKIT_URL}
          onLeave={() => setJoined(null)}
        />
      )}
      {joinErr && <p className="text-sm text-destructive">{joinErr}</p>}

      {d.journey && (
        <Card>
          <CardHeader>
            <CardTitle>Journey</CardTitle>
            <CardDescription>
              {d.journey.summary} · version {d.journey.version}
            </CardDescription>
          </CardHeader>
          <CardContent>
            <JourneyStepper state={d.journey.state} previous={escalatedFrom} />
          </CardContent>
        </Card>
      )}

      {d.journey && NOTES_STATES.includes(d.journey.state) && (
        <VisitNotesForm journeyId={d.journey.id} onSaved={() => load()} />
      )}

      {d.escalation && (
        <Card className="border-destructive/40">
          <CardHeader>
            <CardTitle className="text-destructive">
              Handed to {d.escalation.target.replace("_", " ")} · {d.escalation.status}
            </CardTitle>
            <CardDescription>{d.escalation.reason}</CardDescription>
          </CardHeader>
          <CardContent className="space-y-1 text-sm">
            <p>{d.escalation.summary.reason}</p>
            <p className="text-muted-foreground">{d.escalation.summary.what_was_happening}</p>
          </CardContent>
        </Card>
      )}

      <div className="grid gap-6 lg:grid-cols-3">
        <Card className="lg:col-span-2">
          <CardHeader className="flex-row items-center justify-between">
            <CardTitle>Transcript</CardTitle>
            <label className="flex items-center gap-2 text-xs text-muted-foreground">
              <input
                type="checkbox"
                checked={showEn}
                onChange={(e) => setShowEn(e.target.checked)}
              />
              English translation
            </label>
          </CardHeader>
          <CardContent>
            <ol className="space-y-3">
              {d.transcript.map((t) => (
                <li key={t.seq} className={cn("flex", t.speaker === "agent" && "justify-end")}>
                  <div
                    className={cn(
                      "max-w-[80%] rounded-lg px-3 py-2 text-sm",
                      t.speaker === "caller" ? "bg-muted" : "bg-accent",
                    )}
                  >
                    <p className="mb-0.5 text-[11px] text-muted-foreground">
                      {t.speaker === "caller" ? "Caller" : "Anshin"} · {clock(t.ts)}
                    </p>
                    <p>
                      {t.text}
                      {t.interrupted && (
                        <span className="ml-1 rounded bg-destructive/10 px-1 text-[11px] text-destructive">
                          stopped mid-sentence
                        </span>
                      )}
                    </p>
                    {showEn && t.translation_en && t.translation_en !== t.text && (
                      <p className="mt-1 text-xs italic text-muted-foreground">
                        {t.translation_en}
                      </p>
                    )}
                    {t.sources.length > 0 && (
                      <p className="mt-1 text-[11px] text-primary">
                        source: {t.sources.join(", ")}
                      </p>
                    )}
                  </div>
                </li>
              ))}
            </ol>
          </CardContent>
        </Card>

        <div className="space-y-6">
          {d.patient && (
            <Card>
              <CardHeader>
                <CardTitle>Patient</CardTitle>
                <CardDescription>
                  {d.patient.age} y · {d.patient.gender} · prefers{" "}
                  {LANG_LABEL[d.patient.preferred_lang]}
                  {d.call.caller_relation &&
                    d.call.caller_relation !== "self" &&
                    ` · called by ${d.call.caller_relation}`}
                </CardDescription>
              </CardHeader>
              <CardContent className="divide-y divide-border">
                <MaskedField
                  label="Name"
                  masked={d.patient.name_masked}
                  patientId={d.patient.id}
                  field="name"
                />
                <MaskedField
                  label="Phone"
                  masked={d.patient.phone_masked}
                  patientId={d.patient.id}
                  field="phone"
                />
              </CardContent>
            </Card>
          )}
          {urgencyEvents.length > 0 && (
            <Card>
              <CardHeader>
                <CardTitle>Safety signals</CardTitle>
                <CardDescription>Urgency only rises during a call.</CardDescription>
              </CardHeader>
              <CardContent className="space-y-2 text-xs">
                {urgencyEvents.map((e) => (
                  <div key={e.seq}>
                    <p className="font-medium">
                      {String(e.payload.from)} → {String(e.payload.to)}
                    </p>
                    <ul className="ml-3 list-disc text-muted-foreground">
                      {((e.payload.signals as { source: string; detail: string }[]) ?? []).map(
                        (s, i) => (
                          <li key={i}>
                            {s.source}: {s.detail}
                          </li>
                        ),
                      )}
                    </ul>
                  </div>
                ))}
              </CardContent>
            </Card>
          )}
          <Card>
            <CardHeader>
              <CardTitle>Tool log</CardTitle>
              <CardDescription>LLM proposes · code decides</CardDescription>
            </CardHeader>
            <CardContent>
              <ToolLog tools={d.tools} />
            </CardContent>
          </Card>
        </div>
      </div>

      <Card>
        <CardHeader>
          <CardTitle>Stage timings per turn</CardTitle>
          <LatencyLegend />
        </CardHeader>
        <CardContent className="space-y-2">
          {d.timings.map((t) => (
            <div key={t.turn} className="flex items-center gap-3">
              <span className="w-14 text-xs text-muted-foreground">Turn {t.turn}</span>
              <div className="flex-1">
                <LatencyBar t={t} />
              </div>
            </div>
          ))}
          {d.timings.length === 0 && (
            <p className="text-sm text-muted-foreground">No timings recorded.</p>
          )}
        </CardContent>
      </Card>
    </div>
  );
}
