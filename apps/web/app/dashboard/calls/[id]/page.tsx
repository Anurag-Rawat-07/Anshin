"use client";

import dynamic from "next/dynamic";
import Link from "next/link";
import { useParams } from "next/navigation";
import { useCallback, useEffect, useState } from "react";
import { ArrowLeft, Headphones, Siren } from "lucide-react";
import { DemoCodes } from "@/components/DemoCodes";
import { JourneyStepper } from "@/components/JourneyStepper";
import { MaskedField } from "@/components/MaskedField";
import { ToolLog } from "@/components/ToolLog";
import { VisitNotesForm } from "@/components/VisitNotesForm";
import { Badge } from "@/components/ui/badge";
import { Button } from "@/components/ui/button";
import { Switch } from "@/components/ui/switch";
import { Card, CardContent, CardDescription, CardHeader, CardTitle } from "@/components/ui/card";
import { LIVEKIT_URL, api } from "@/lib/api";
import { isSample, outcomeOf } from "@/lib/labels";
import type { CallDetail, JourneyState, StaffJoinResponse } from "@/lib/types";
import { LANG_LABEL, clock, cn, duration, lowerFirst } from "@/lib/utils";
import { useLiveEvents } from "@/lib/ws";

/** After the booking is confirmed, the doctor can write visit notes (A5.1). */
const NOTES_STATES: JourneyState[] = ["REMIND_RESCHEDULE", "QUEUE_VISIT_DAY", "FOLLOW_UP"];
const INDIC = /[ऀ-ॿಀ-೿]/;
const TONE = {
  success: "success",
  warning: "warning",
  danger: "destructive",
  muted: "muted",
} as const;

const StaffCallRoom = dynamic(() => import("@/components/StaffCallRoom"), { ssr: false });

export default function CallDetailPage() {
  const { id } = useParams<{ id: string }>();
  const [d, setD] = useState<CallDetail | null>(null);
  const [err, setErr] = useState<string | null>(null);
  const [showEn, setShowEn] = useState(true);
  const [en, setEn] = useState<Record<string, string | null>>({});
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

  // Live calls have no stored translation: ask for the English of what is on screen.
  useEffect(() => {
    if (!showEn || !d) return;
    const missing = d.transcript
      .map((t) => t.text)
      .filter((t) => INDIC.test(t) && !(t in en))
      .filter((t) => !d.transcript.find((x) => x.text === t)?.translation_en);
    if (missing.length === 0) return;
    api
      .translate(Array.from(new Set(missing)))
      .then((r) =>
        setEn((prev) => ({ ...prev, ...Object.fromEntries(r.items.map((i) => [i.text, i.en])) })),
      )
      .catch(() =>
        setEn((prev) => ({ ...prev, ...Object.fromEntries(missing.map((t) => [t, null])) })),
      );
  }, [showEn, d, en]);

  if (err)
    return (
      <p className="text-sm text-destructive">
        Couldn&apos;t load this call. <Link href="/dashboard">Back to the front desk</Link>.
      </p>
    );
  if (!d) return <p className="text-sm text-muted-foreground">Loading the call…</p>;

  const escalatedFrom = [...d.events]
    .reverse()
    .find((e) => e.type === "journey.state_changed" && e.payload.to === "ESCALATED")?.payload
    .from as JourneyState | undefined;
  const urgencyEvents = d.events.filter((e) => e.type === "urgency.changed");
  const live = d.call.status === "live";
  const out = outcomeOf(d.call.outcome);

  return (
    <div className="space-y-6">
      <div className="flex flex-wrap items-center gap-3">
        <Link
          href="/dashboard"
          className="grid h-8 w-8 place-items-center rounded-lg text-muted-foreground hover:bg-muted hover:text-foreground"
          aria-label="Back to the front desk"
        >
          <ArrowLeft className="h-4 w-4" />
        </Link>
        <div>
          <h1 className="text-xl font-semibold tracking-tight">
            {d.patient?.name_masked ?? "Unknown caller"}
            {isSample(d.call.id) && (
              <span className="ml-2 align-middle text-xs font-normal text-muted-foreground">
                Sample call
              </span>
            )}
          </h1>
          <p className="text-sm text-muted-foreground">
            {clock(d.call.started_at)} · {duration(d.call.duration_s)} ·{" "}
            {LANG_LABEL[d.call.lang] ?? d.call.lang}
            {d.call.caller_relation &&
              d.call.caller_relation !== "self" &&
              ` · called by ${d.call.caller_relation}`}
          </p>
        </div>
        {live ? (
          <Badge variant="success">
            <span className="h-1.5 w-1.5 animate-pulse rounded-full bg-success" /> On the line
          </Badge>
        ) : (
          <Badge variant={TONE[out.tone]}>{out.label}</Badge>
        )}
        {d.journey?.urgency && d.journey.urgency !== "LOW" && (
          <Badge variant={d.journey.urgency === "HIGH" ? "destructive" : "warning"}>
            {d.journey.urgency === "HIGH" ? "Urgent" : "Needs care"}
          </Badge>
        )}
        <div className="ml-auto">
          <Button
            variant={d.escalation && live ? "destructive" : "outline"}
            size="sm"
            disabled={!live || !d.escalation || !!joined}
            title={
              !live
                ? "The call has ended"
                : d.escalation
                  ? "Join the call. Anshin stops talking."
                  : "Only calls handed to a person can be joined"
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
            <Headphones className="h-4 w-4" /> Join the call
          </Button>
        </div>
      </div>
      {joined && (
        <StaffCallRoom
          token={joined.token}
          serverUrl={joined.url ?? LIVEKIT_URL}
          onLeave={() => setJoined(null)}
        />
      )}
      {joinErr && <p className="text-sm text-destructive">{joinErr}</p>}
      {live && <DemoCodes callId={d.call.id} />}

      {d.escalation && (
        <div className="flex items-start gap-3 rounded-xl border border-destructive/25 bg-destructive-soft px-4 py-3">
          <Siren className="mt-0.5 h-4 w-4 shrink-0 text-destructive" />
          <div className="text-sm">
            <p className="font-semibold text-destructive">
              Handed to the {d.escalation.target === "duty_nurse" ? "duty nurse" : "front desk"}
              {d.escalation.status === "closed"
                ? " · resolved"
                : d.escalation.status === "accepted"
                  ? ` · ${d.escalation.accepted_by ?? "staff"} has it`
                  : " · waiting"}
            </p>
            <p>{d.escalation.summary.reason ?? d.escalation.reason}</p>
            {d.escalation.summary.what_was_happening && (
              <p className="text-muted-foreground">
                Anshin was {lowerFirst(d.escalation.summary.what_was_happening)}.
              </p>
            )}
          </div>
          <Link
            href={`/dashboard/nurse#${d.escalation.id}`}
            className="ml-auto shrink-0 text-sm font-medium text-primary hover:underline"
          >
            Open in nurse queue
          </Link>
        </div>
      )}

      {d.journey && (
        <Card>
          <CardHeader>
            <CardTitle>Where this patient is</CardTitle>
            <CardDescription>{d.journey.summary}</CardDescription>
          </CardHeader>
          <CardContent>
            <JourneyStepper state={d.journey.state} previous={escalatedFrom} />
          </CardContent>
        </Card>
      )}

      {d.journey && NOTES_STATES.includes(d.journey.state) && (
        <VisitNotesForm journeyId={d.journey.id} onSaved={() => load()} />
      )}

      <div className="grid gap-6 lg:grid-cols-3">
        <Card className="lg:col-span-2">
          <CardHeader className="flex-row items-center justify-between">
            <CardTitle>Conversation</CardTitle>
            <label className="inline-flex cursor-pointer select-none items-center gap-2 text-xs font-medium text-muted-foreground">
              Show English
              <Switch checked={showEn} onChange={setShowEn} size="sm" />
            </label>
          </CardHeader>
          <CardContent>
            <ol className="space-y-3">
              {d.transcript.map((t) => {
                const english = t.translation_en ?? en[t.text] ?? null;
                return (
                  <li key={t.seq} className={cn("flex", t.speaker === "agent" && "justify-end")}>
                    <div
                      className={cn(
                        "max-w-[80%] rounded-2xl px-3.5 py-2 text-sm",
                        t.speaker === "caller"
                          ? "rounded-bl-md bg-muted"
                          : "rounded-br-md bg-accent",
                      )}
                    >
                      <p className="mb-0.5 text-[11px] text-muted-foreground">
                        {t.speaker === "caller" ? "Caller" : "Anshin"} · {clock(t.ts)}
                      </p>
                      <p>
                        {t.text}
                        {t.interrupted && (
                          <span className="ml-1 rounded bg-destructive-soft px-1 text-[11px] text-destructive">
                            cut off here
                          </span>
                        )}
                      </p>
                      {showEn && english && english !== t.text && (
                        <p className="mt-1 text-xs italic text-muted-foreground">{english}</p>
                      )}
                      {t.sources.length > 0 && (
                        <p className="mt-1 text-[11px] text-primary">
                          from the approved document: {t.sources.join(", ")}
                        </p>
                      )}
                    </div>
                  </li>
                );
              })}
              {d.transcript.length === 0 && (
                <li className="text-sm text-muted-foreground">Nothing said yet.</li>
              )}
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
                </CardDescription>
              </CardHeader>
              <CardContent className="divide-y divide-border">
                <MaskedField
                  label="Name"
                  masked={d.patient.name_masked}
                  of={{ patient_id: d.patient.id }}
                  field="name"
                />
                <MaskedField
                  label="Phone"
                  masked={d.patient.phone_masked}
                  of={{ patient_id: d.patient.id }}
                  field="phone"
                />
              </CardContent>
            </Card>
          )}
          {urgencyEvents.length > 0 && (
            <Card>
              <CardHeader>
                <CardTitle>Why it was flagged</CardTitle>
                <CardDescription>Urgency can only go up during a call, never down.</CardDescription>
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
              <CardTitle>What Anshin did</CardTitle>
              <CardDescription>
                Each step Anshin asked for, and whether our checks allowed it.
              </CardDescription>
            </CardHeader>
            <CardContent>
              <ToolLog tools={d.tools} />
            </CardContent>
          </Card>
        </div>
      </div>
    </div>
  );
}
