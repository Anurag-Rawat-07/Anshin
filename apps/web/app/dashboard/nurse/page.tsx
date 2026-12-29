"use client";

import dynamic from "next/dynamic";
import Link from "next/link";
import { useCallback, useEffect, useState } from "react";
import {
  ArrowRight,
  BellRing,
  CheckCircle2,
  Headphones,
  HeartPulse,
  History,
  Languages,
  PhoneOutgoing,
  UserCheck,
} from "lucide-react";
import { MaskedField } from "@/components/MaskedField";
import { Badge } from "@/components/ui/badge";
import { Button } from "@/components/ui/button";
import { EmptyState, Segmented } from "@/components/ui/card";
import { LIVEKIT_URL, api } from "@/lib/api";
import { useArrivals, useNow } from "@/lib/hooks";
import { VERDICT, VERDICTS, isSample, needsTalk, rungText, verdictCounts } from "@/lib/labels";
import type {
  AlarmVerdict,
  Escalation,
  EventType,
  ResolveMode,
  StaffJoinResponse,
} from "@/lib/types";
import { LANG_LABEL, clock, cn, errorText, lowerFirst, waited } from "@/lib/utils";
import { useLiveEvents } from "@/lib/ws";

// livekit-client touches browser APIs; load it on the client only.
const StaffCallRoom = dynamic(() => import("@/components/StaffCallRoom"), { ssr: false });

const RELOAD_ON = new Set<EventType>([
  "escalation.created",
  "escalation.updated",
  "journey.state_changed",
  "call.ended",
]);

function UrgencyLabel({ e }: { e: Escalation }) {
  if (e.urgency === "HIGH") return <Badge variant="destructive">Urgent</Badge>;
  if (e.urgency === "MEDIUM") return <Badge variant="warning">Needs care</Badge>;
  return <Badge variant="muted">Routine</Badge>;
}

/** The caller's last words, with an English view for staff who don't read the language. */
function LastWords({ title, lines }: { title: string; lines: string[] }) {
  const [en, setEn] = useState<(string | null)[] | null>(null);
  const [show, setShow] = useState(false);
  const needsEnglish = lines.some((l) => /[ऀ-ॿಀ-೿]/.test(l));
  const toggle = async () => {
    if (!show && en?.length !== lines.length) {
      try {
        const r = await api.translate(lines);
        setEn(r.items.map((i) => i.en));
      } catch {
        setEn(lines.map(() => null));
      }
    }
    setShow((s) => !s);
  };
  return (
    <div className="rounded-lg bg-muted/60 px-3 py-2">
      <div className="mb-1 flex items-center justify-between">
        <p className="text-xs font-medium text-muted-foreground">{title}</p>
        {needsEnglish && (
          <button
            onClick={toggle}
            className="inline-flex items-center gap-1 text-xs font-medium text-primary hover:underline"
          >
            <Languages className="h-3 w-3" /> {show ? "Original" : "English"}
          </button>
        )}
      </div>
      <div className="space-y-1 text-sm">
        {lines.map((u, i) => (
          <p key={i}>
            “{show && en?.[i] ? en[i] : u}”
            {show && en && en[i] === null && (
              <span className="ml-1 text-xs text-muted-foreground">(no English copy)</span>
            )}
          </p>
        ))}
      </div>
    </div>
  );
}

/** B-07: who was rung, and the urgent callback when nobody joined in time. */
function Ladder({
  e,
  busy,
  onCalledBack,
}: {
  e: Escalation;
  busy: boolean;
  onCalledBack: () => void;
}) {
  const callback = e.callback?.status === "open" ? e.callback : null;
  if (!e.rung_to.length && !callback) return null;
  return (
    <div className="space-y-2 rounded-lg border border-border px-3 py-2 text-sm">
      {e.rung_to.length > 0 && (
        <p className="flex items-center gap-2">
          <BellRing
            className={cn(
              "h-4 w-4 shrink-0",
              e.ringing ? "text-destructive motion-safe:animate-pulse" : "text-muted-foreground",
            )}
          />
          <span>
            {rungText(e.rung_to)}
            {e.joined_at
              ? `. A person joined at ${clock(e.joined_at)}.`
              : e.ringing && e.call_live
                ? ". Rings until someone joins the call."
                : ""}
          </span>
        </p>
      )}
      {callback && (
        <div className="flex flex-wrap items-center gap-x-3 gap-y-2">
          <PhoneOutgoing className="h-4 w-4 shrink-0 text-destructive" />
          <span className="font-medium">
            Call back{callback.due_at ? ` by ${clock(callback.due_at)}` : " now"}
          </span>
          {e.phone_masked ? (
            <MaskedField
              label="Phone"
              masked={e.phone_masked}
              of={{ escalation_id: e.id }}
              field="phone"
              compact
            />
          ) : (
            <span className="text-muted-foreground">No number: the call did not show one</span>
          )}
          <Button
            size="sm"
            variant="outline"
            className="ml-auto"
            onClick={onCalledBack}
            disabled={busy}
          >
            I called back
          </Button>
        </div>
      )}
    </div>
  );
}

const TALK = "Three times misuse in 30 days: a staff member should speak with this caller.";

/** Earlier alarms from the same number. Only information: nothing about this call changes. */
function EarlierAlarms({ e }: { e: Escalation }) {
  const n = e.earlier_alarms;
  if (!n?.times || e.target !== "duty_nurse") return null;
  const said = verdictCounts(n);
  return (
    <div className="flex gap-2 text-sm">
      <History className="mt-0.5 h-4 w-4 shrink-0 text-muted-foreground" />
      <p>
        {n.times === 1 ? "1 earlier alarm" : `${n.times} earlier alarms`} from this number in 30
        days{said && `: ${said}`}.{" "}
        <span className="text-muted-foreground">This call can still be real.</span>
        {needsTalk(e) && <span className="block font-medium">{TALK}</span>}
      </p>
    </div>
  );
}

function CaseCard({
  e,
  onChange,
  fresh,
  focused,
}: {
  e: Escalation;
  onChange: () => void;
  fresh: boolean;
  focused: boolean;
}) {
  const now = useNow(30000);
  const [joined, setJoined] = useState<StaffJoinResponse | null>(null);
  const [msg, setMsg] = useState<string | null>(null);
  const [busy, setBusy] = useState(false);
  const [verdict, setVerdict] = useState<AlarmVerdict | "">("");
  const alarm = e.target === "duty_nurse";
  const cannotClose = busy || (alarm && !verdict);

  const act = async (fn: () => Promise<unknown>) => {
    setBusy(true);
    setMsg(null);
    try {
      await fn();
    } catch (err) {
      setMsg(errorText(err));
    } finally {
      setBusy(false);
      onChange();
    }
  };
  const join = () => act(async () => setJoined(await api.joinEscalation(e.id)));
  const accept = () => act(() => api.acceptEscalation(e.id));
  const calledBack = () => act(async () => e.callback && (await api.closeCallback(e.callback.id)));
  const resolve = (mode: ResolveMode) =>
    act(async () => {
      await api.resolveEscalation(e.id, mode, verdict || null);
      setJoined(null);
    });

  const s = e.summary;
  const who = [
    s.lang && LANG_LABEL[s.lang],
    s.caller_relation && s.caller_relation !== "self" && `called by ${s.caller_relation}`,
  ].filter(Boolean);
  const bar =
    e.urgency === "HIGH" ? "bg-destructive" : e.urgency === "MEDIUM" ? "bg-warning" : "bg-border";

  return (
    <article
      id={e.id}
      className={cn(
        "relative overflow-hidden rounded-xl border border-border bg-card pl-1.5 shadow-[0_1px_2px_rgba(16,24,40,0.04)]",
        fresh && "animate-arrive",
        focused && "ring-2 ring-primary/40",
      )}
    >
      <span className={cn("absolute inset-y-0 left-0 w-1.5", bar)} aria-hidden />
      <div className="space-y-3 px-5 py-4">
        <div className="flex flex-wrap items-center gap-2">
          <UrgencyLabel e={e} />
          <span className="text-xs font-medium text-muted-foreground">
            {e.target === "duty_nurse" ? "Duty nurse" : "Front desk"}
          </span>
          {isSample(e.call_id) && (
            <span className="rounded bg-muted px-1.5 py-0.5 text-[11px] text-muted-foreground">
              Sample
            </span>
          )}
          <span className="ml-auto text-xs text-muted-foreground">
            {e.status === "accepted" && e.accepted_by ? (
              <span className="inline-flex items-center gap-1 font-medium text-foreground">
                <UserCheck className="h-3.5 w-3.5 text-success" /> {e.accepted_by} has this
                {e.accepted_at && ` since ${clock(e.accepted_at)}`}
              </span>
            ) : (
              `waiting ${waited(e.created_at, now)}`
            )}
          </span>
        </div>

        <div>
          <p className="text-sm text-muted-foreground">
            <span className="font-semibold text-foreground">
              {s.patient_label ?? "Unknown caller"}
            </span>
            {who.length > 0 && ` · ${who.join(" · ")}`}
          </p>
          <p className="mt-1 text-lg font-semibold leading-snug">{s.reason ?? e.reason}</p>
          {s.what_was_happening && (
            <p className="mt-0.5 text-sm text-muted-foreground">
              When Anshin handed over, she was {lowerFirst(s.what_was_happening)}.
            </p>
          )}
        </div>

        <EarlierAlarms e={e} />
        <Ladder e={e} busy={busy} onCalledBack={calledBack} />

        {s.last_utterances && s.last_utterances.length > 0 && (
          <LastWords title="What the caller said last" lines={s.last_utterances} />
        )}
        {s.said_while_waiting && s.said_while_waiting.length > 0 && (
          <LastWords title="Said while waiting" lines={s.said_while_waiting} />
        )}

        {joined && (
          <StaffCallRoom
            token={joined.token}
            serverUrl={joined.url ?? LIVEKIT_URL}
            onLeave={() => setJoined(null)}
          />
        )}

        {alarm && (
          <div className="flex flex-wrap items-center gap-x-3 gap-y-2 border-t border-border pt-3">
            <span className="text-sm">What was it?</span>
            <Segmented
              value={verdict}
              onChange={setVerdict}
              options={VERDICTS.map((v) => ({ value: v, label: VERDICT[v] }))}
            />
            {!verdict && (
              <span className="text-xs text-muted-foreground">Choose one to close the case.</span>
            )}
          </div>
        )}

        <div
          className={cn(
            "flex flex-wrap items-center gap-2",
            !alarm && "border-t border-border pt-3",
          )}
        >
          {e.call_live && !joined && (
            <Button
              size="sm"
              variant={e.urgency === "HIGH" ? "destructive" : "default"}
              onClick={join}
              disabled={busy}
            >
              <Headphones className="h-4 w-4" /> Join the call
            </Button>
          )}
          {e.status === "open" && (
            <Button size="sm" variant="outline" onClick={accept} disabled={busy}>
              <UserCheck className="h-4 w-4" /> I&apos;ll take this
            </Button>
          )}
          {e.call_id && (
            <Button asChild variant="ghost" size="sm">
              <Link href={`/dashboard/calls/${e.call_id}`}>
                Full call <ArrowRight className="h-3.5 w-3.5" />
              </Link>
            </Button>
          )}
          <div className="ml-auto flex flex-wrap items-center gap-2">
            {e.journey_id ? (
              <>
                <span className="text-xs text-muted-foreground">Close the case:</span>
                <Button
                  size="sm"
                  variant="outline"
                  onClick={() => resolve("previous")}
                  disabled={cannotClose}
                  title="Bookings resume and Anshin picks up where she stopped"
                >
                  <CheckCircle2 className="h-4 w-4 text-success" /> Anshin can carry on
                </Button>
                <Button
                  size="sm"
                  variant="ghost"
                  onClick={() => resolve("close")}
                  disabled={cannotClose}
                  title="Nothing more for Anshin to do on this patient's journey"
                >
                  Close the journey
                </Button>
              </>
            ) : (
              <Button
                size="sm"
                variant="outline"
                onClick={() => resolve("close")}
                disabled={cannotClose}
                title="The caller was not identified, so there is no journey to change"
              >
                <CheckCircle2 className="h-4 w-4 text-success" /> Close the case
              </Button>
            )}
          </div>
        </div>
        {msg && <p className="text-sm text-destructive">{msg}</p>}
      </div>
    </article>
  );
}

function ResolvedRow({ e }: { e: Escalation }) {
  return (
    <li className="flex flex-wrap items-center gap-x-4 gap-y-1 px-4 py-2.5 text-sm">
      <CheckCircle2 className="h-4 w-4 shrink-0 text-success" />
      <span className="font-medium">{e.summary.patient_label ?? "Unknown caller"}</span>
      <span className="min-w-0 flex-1 truncate text-muted-foreground">
        {e.summary.reason ?? e.reason}
      </span>
      {e.verdict && (
        <Badge variant={e.verdict === "emergency" ? "destructive" : "muted"}>
          {VERDICT[e.verdict]}
        </Badge>
      )}
      <span className="text-xs text-muted-foreground">
        {e.accepted_by ? `by ${e.accepted_by}` : "closed"} · {clock(e.created_at)}
      </span>
      {e.call_id && (
        <Link
          href={`/dashboard/calls/${e.call_id}`}
          className="text-xs font-medium text-primary hover:underline"
        >
          Open call
        </Link>
      )}
      {e.verdict === "misuse" && needsTalk(e) && (
        <p className="w-full pl-8 text-sm font-medium">{TALK}</p>
      )}
    </li>
  );
}

export default function NurseQueuePage() {
  const [items, setItems] = useState<Escalation[]>([]);
  const [tab, setTab] = useState<"open" | "done">("open");
  const [focus, setFocus] = useState<string | null>(null);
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
    setFocus(window.location.hash.slice(1) || null);
  }, [load]);
  useEffect(() => {
    if (focus) document.getElementById(focus)?.scrollIntoView({ block: "center" });
  }, [focus, items.length]);
  useLiveEvents((e) => {
    if (!e.replay && RELOAD_ON.has(e.type)) load();
  });

  const open = items
    .filter((e) => e.status !== "closed")
    .sort((a, b) => Number(b.urgency === "HIGH") - Number(a.urgency === "HIGH"));
  const done = items.filter((e) => e.status === "closed");
  const fresh = useArrivals(items.map((e) => e.id));
  const said = verdictCounts({
    emergency: done.filter((e) => e.verdict === "emergency").length,
    worry: done.filter((e) => e.verdict === "worry").length,
    misuse: done.filter((e) => e.verdict === "misuse").length,
  });

  return (
    <div className="space-y-5">
      <div className="flex flex-wrap items-end justify-between gap-3">
        <div>
          <h1 className="text-2xl font-semibold tracking-tight">Nurse queue</h1>
          <p className="mt-0.5 max-w-xl text-sm text-muted-foreground">
            Calls Anshin has handed to a person. Take the case, talk to the patient, then close it.
            Only staff can close a case, and every step is logged. When you join a call, Anshin
            stops talking.
          </p>
        </div>
        <Segmented
          value={tab}
          onChange={setTab}
          options={[
            { value: "open", label: `Waiting · ${open.length}` },
            { value: "done", label: `Resolved · ${done.length}` },
          ]}
        />
      </div>

      {tab === "open" ? (
        open.length === 0 ? (
          <EmptyState icon={HeartPulse} title="No one is waiting">
            When a caller mentions something like chest pain, or asks for a person, Anshin stops and
            the case lands here with a summary. Try it from{" "}
            <Link href="/call" className="font-medium text-primary hover:underline">
              Call
            </Link>
            .
          </EmptyState>
        ) : (
          <div className={cn("grid items-start gap-4", open.length > 1 && "xl:grid-cols-2")}>
            {open.map((e) => (
              <CaseCard
                key={e.id}
                e={e}
                onChange={load}
                fresh={fresh.has(e.id)}
                focused={focus === e.id}
              />
            ))}
          </div>
        )
      ) : done.length === 0 ? (
        <EmptyState icon={CheckCircle2} title="Nothing resolved yet" />
      ) : (
        <div className="space-y-3">
          {said && <p className="text-sm text-muted-foreground">What the alarms were: {said}.</p>}
          <ul className="divide-y divide-border overflow-hidden rounded-xl border border-border bg-card">
            {done.map((e) => (
              <ResolvedRow key={e.id} e={e} />
            ))}
          </ul>
        </div>
      )}
    </div>
  );
}
