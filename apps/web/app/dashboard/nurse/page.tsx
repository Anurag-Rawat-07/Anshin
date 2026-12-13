"use client";

import dynamic from "next/dynamic";
import Link from "next/link";
import { useCallback, useEffect, useState } from "react";
import {
  ArrowRight,
  CheckCircle2,
  Headphones,
  HeartPulse,
  Languages,
  UserCheck,
} from "lucide-react";
import { Badge } from "@/components/ui/badge";
import { Button } from "@/components/ui/button";
import { EmptyState, Segmented } from "@/components/ui/card";
import { LIVEKIT_URL, api } from "@/lib/api";
import { useArrivals, useNow } from "@/lib/hooks";
import { isSample } from "@/lib/labels";
import type { Escalation, ResolveMode, StaffJoinResponse } from "@/lib/types";
import { LANG_LABEL, clock, cn, lowerFirst, waited } from "@/lib/utils";
import { useLiveEvents } from "@/lib/ws";

// livekit-client touches browser APIs; load it on the client only.
const StaffCallRoom = dynamic(() => import("@/components/StaffCallRoom"), { ssr: false });

function errorText(err: unknown): string {
  const raw = String(err).replace(/^Error: \d+ /, "");
  try {
    const detail = JSON.parse(raw).detail;
    if (typeof detail === "string") return detail;
  } catch {
    /* not JSON */
  }
  return raw;
}

function UrgencyLabel({ e }: { e: Escalation }) {
  if (e.urgency === "HIGH") return <Badge variant="destructive">Urgent</Badge>;
  if (e.urgency === "MEDIUM") return <Badge variant="warning">Needs care</Badge>;
  return <Badge variant="muted">Routine</Badge>;
}

/** The caller's last words, with an English view for staff who don't read the language. */
function LastWords({ lines }: { lines: string[] }) {
  const [en, setEn] = useState<(string | null)[] | null>(null);
  const [show, setShow] = useState(false);
  const needsEnglish = lines.some((l) => /[ऀ-ॿಀ-೿]/.test(l));
  const toggle = async () => {
    if (!show && en === null) {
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
        <p className="text-xs font-medium text-muted-foreground">What the caller said last</p>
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
            {show && en && !en[i] && (
              <span className="ml-1 text-xs text-muted-foreground">(no English copy)</span>
            )}
          </p>
        ))}
      </div>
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
  const resolve = (mode: ResolveMode) =>
    act(async () => {
      await api.resolveEscalation(e.id, mode);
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

        {s.last_utterances && s.last_utterances.length > 0 && (
          <LastWords lines={s.last_utterances} />
        )}

        {joined && (
          <StaffCallRoom
            token={joined.token}
            serverUrl={joined.url ?? LIVEKIT_URL}
            onLeave={() => setJoined(null)}
          />
        )}

        <div className="flex flex-wrap items-center gap-2 border-t border-border pt-3">
          {e.call_id && !joined && (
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
            <span className="text-xs text-muted-foreground">Close the case:</span>
            <Button
              size="sm"
              variant="outline"
              onClick={() => resolve("previous")}
              disabled={busy}
              title="Bookings resume and Anshin picks up where she stopped"
            >
              <CheckCircle2 className="h-4 w-4 text-success" /> Anshin can carry on
            </Button>
            <Button
              size="sm"
              variant="ghost"
              onClick={() => resolve("close")}
              disabled={busy}
              title="Nothing more for Anshin to do on this patient's journey"
            >
              Close the journey
            </Button>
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
    if ((e.type === "escalation.created" || e.type === "journey.state_changed") && !e.replay)
      load();
  });

  const open = items
    .filter((e) => e.status !== "closed")
    .sort((a, b) => Number(b.urgency === "HIGH") - Number(a.urgency === "HIGH"));
  const done = items.filter((e) => e.status === "closed");
  const fresh = useArrivals(items.map((e) => e.id));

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
        <ul className="divide-y divide-border overflow-hidden rounded-xl border border-border bg-card">
          {done.map((e) => (
            <ResolvedRow key={e.id} e={e} />
          ))}
        </ul>
      )}
    </div>
  );
}
