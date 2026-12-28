"use client";

import Link from "next/link";
import { useCallback, useEffect, useRef, useState } from "react";
import { BellRing, Volume2, VolumeX, X } from "lucide-react";
import { UrgencyBadge } from "./UrgencyBadge";
import { api } from "@/lib/api";
import { useNow } from "@/lib/hooks";
import { rungText } from "@/lib/labels";
import { isEvent, type Escalation } from "@/lib/types";
import { elapsed } from "@/lib/utils";
import { useLiveEvents } from "@/lib/ws";

const SHOW_MS = 20000; // a front-desk request; an urgent case stays until somebody comes
const CHIME_EVERY_MS = 4000;

/** Two-tone chime from Web Audio (no audio file). HIGH repeats it. */
function chime(ctx: AudioContext, urgent: boolean) {
  const tones = urgent ? [880, 660, 880, 660] : [660, 880];
  tones.forEach((f, i) => {
    const t = ctx.currentTime + i * 0.22;
    const osc = ctx.createOscillator();
    const gain = ctx.createGain();
    osc.frequency.value = f;
    gain.gain.setValueAtTime(0.0001, t);
    gain.gain.exponentialRampToValueAtTime(0.25, t + 0.02);
    gain.gain.exponentialRampToValueAtTime(0.0001, t + 0.2);
    osc.connect(gain).connect(ctx.destination);
    osc.start(t);
    osc.stop(t + 0.21);
  });
}

/**
 * J3.2, B-07: an alert on every staff page when Anshin hands a call to a person. An urgent
 * case rings, on the screen and with a sound, until a person is in the call. "I'll take this"
 * makes it quiet until the ladder rings again. Browsers only allow sound after the user has
 * clicked the page once; until then the alert says so.
 */
export function EscalationAlerts() {
  const [cases, setCases] = useState<Escalation[]>([]);
  const [requests, setRequests] = useState<Record<string, number>>({});
  const [quiet, setQuiet] = useState<Set<string>>(new Set());
  const [soundOn, setSoundOn] = useState(true);
  const [blocked, setBlocked] = useState(false);
  const audio = useRef<AudioContext | null>(null);
  const now = useNow(1000);

  const load = useCallback(() => {
    api
      .nurseQueue()
      .then(setCases)
      .catch(() => {}); // the next event tries again
  }, []);
  useEffect(load, [load]);

  const ring = useCallback((urgent: boolean) => {
    if (!audio.current) audio.current = new AudioContext();
    if (audio.current.state === "suspended") setBlocked(true);
    else chime(audio.current, urgent);
  }, []);

  // Unlock audio on the first click anywhere (browser autoplay rules).
  useEffect(() => {
    const unlock = () => {
      if (!audio.current) audio.current = new AudioContext();
      audio.current
        .resume()
        .then(() => setBlocked(false))
        .catch(() => {});
    };
    window.addEventListener("pointerdown", unlock);
    return () => window.removeEventListener("pointerdown", unlock);
  }, []);

  const mute = (id: string, on: boolean) =>
    setQuiet((q) => {
      const next = new Set(q);
      if (on) next.add(id);
      else next.delete(id);
      return next;
    });

  useLiveEvents((e) => {
    if (e.replay) return;
    if (isEvent(e, "escalation.created")) {
      const { escalation_id: id, target, urgency } = e.payload;
      if (target === "front_desk" && urgency !== "HIGH") {
        setRequests((r) => ({ ...r, [id]: Date.now() }));
        if (soundOn) ring(false);
      }
      load();
    } else if (isEvent(e, "escalation.updated") && e.payload.action !== "words") {
      if (e.payload.action === "accepted") mute(e.payload.escalation_id, true);
      if (e.payload.ringing.length) mute(e.payload.escalation_id, false);
      load();
    }
  });

  const ringing = cases.filter((c) => c.ringing && !quiet.has(c.id));
  const loud = ringing.length > 0 && soundOn;
  useEffect(() => {
    if (!loud) return;
    ring(true);
    const t = setInterval(() => ring(true), CHIME_EVERY_MS);
    return () => clearInterval(t);
  }, [loud, ring]);

  const shown = [
    ...ringing,
    ...cases.filter((c) => c.status === "open" && now - (requests[c.id] ?? 0) < SHOW_MS),
  ].slice(0, 3);
  if (!shown.length) return null;
  return (
    <div
      className="fixed right-4 top-16 z-50 w-[380px] max-w-[calc(100vw-2rem)] space-y-2"
      role="alert"
      aria-live="assertive"
    >
      {shown.map((c) => (
        <div key={c.id} className="rounded-xl border border-destructive/30 bg-card p-3.5 shadow-lg">
          <div className="flex items-center gap-2">
            <BellRing className="h-4 w-4 text-destructive motion-safe:animate-pulse" />
            <span className="text-sm font-semibold">
              {c.target === "duty_nurse" ? "The duty nurse is needed" : "The front desk is needed"}
            </span>
            <UrgencyBadge urgency={c.urgency} />
            {c.ringing ? (
              <span className="ml-auto font-mono text-xs tabular-nums text-destructive">
                {elapsed(c.ringing_since ?? c.created_at, now)}
              </span>
            ) : (
              <button
                className="ml-auto text-muted-foreground hover:text-foreground"
                aria-label="Dismiss"
                onClick={() => setRequests((r) => ({ ...r, [c.id]: 0 }))}
              >
                <X className="h-4 w-4" />
              </button>
            )}
          </div>
          <p className="mt-1 line-clamp-3 text-sm">
            {c.summary.patient_label ?? "Unknown caller"}. {c.summary.reason ?? c.reason}
          </p>
          {c.rung_to.length > 0 && (
            <p className="mt-1 text-xs text-muted-foreground">{rungText(c.rung_to)}</p>
          )}
          <div className="mt-2 flex items-center gap-3 text-xs">
            <Link
              href={`/dashboard/nurse#${c.id}`}
              className="font-medium text-primary hover:underline"
            >
              Open the case
            </Link>
            {c.call_id && (
              <Link href={`/dashboard/calls/${c.call_id}`} className="text-primary hover:underline">
                See the call
              </Link>
            )}
            <button
              className="ml-auto flex items-center gap-1 text-muted-foreground"
              onClick={() => setSoundOn((s) => !s)}
            >
              {soundOn ? <Volume2 className="h-3.5 w-3.5" /> : <VolumeX className="h-3.5 w-3.5" />}
              {soundOn ? (blocked ? "click anywhere to allow sound" : "sound on") : "muted"}
            </button>
          </div>
        </div>
      ))}
    </div>
  );
}
