"use client";

import Link from "next/link";
import { useCallback, useEffect, useRef, useState } from "react";
import { BellRing, Volume2, VolumeX, X } from "lucide-react";
import { UrgencyBadge } from "./UrgencyBadge";
import { isEvent, type EventPayloads } from "@/lib/types";
import { useLiveEvents } from "@/lib/ws";

type Alert = EventPayloads["escalation.created"] & { at: number; call_id: string | null };

const SHOW_MS = 20000;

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
 * J3.2: a toast and a sound on every staff page when Anshin hands a call to a person.
 * Browsers only allow sound after the user has clicked the page once; until then the
 * toast says so.
 */
export function EscalationAlerts() {
  const [alerts, setAlerts] = useState<Alert[]>([]);
  const [soundOn, setSoundOn] = useState(true);
  const [blocked, setBlocked] = useState(false);
  const audio = useRef<AudioContext | null>(null);

  const ctx = useCallback(() => {
    if (!audio.current && typeof window !== "undefined") audio.current = new AudioContext();
    return audio.current;
  }, []);

  // Unlock audio on the first click anywhere (browser autoplay rules).
  useEffect(() => {
    const unlock = () => {
      ctx()
        ?.resume()
        .then(() => setBlocked(false))
        .catch(() => {});
    };
    window.addEventListener("pointerdown", unlock);
    return () => window.removeEventListener("pointerdown", unlock);
  }, [ctx]);

  useLiveEvents((e) => {
    if (e.replay || !isEvent(e, "escalation.created")) return;
    setAlerts((a) => [{ ...e.payload, at: Date.now(), call_id: e.call_id }, ...a].slice(0, 3));
    const c = ctx();
    if (soundOn && c) {
      if (c.state === "suspended") setBlocked(true);
      else chime(c, e.payload.urgency === "HIGH");
    }
  });

  useEffect(() => {
    if (!alerts.length) return;
    const t = setInterval(
      () => setAlerts((a) => a.filter((x) => Date.now() - x.at < SHOW_MS)),
      1000,
    );
    return () => clearInterval(t);
  }, [alerts.length]);

  if (!alerts.length) return null;
  return (
    <div
      className="fixed right-4 top-16 z-50 w-[380px] space-y-2"
      role="alert"
      aria-live="assertive"
    >
      {alerts.map((a) => (
        <div
          key={a.escalation_id + a.at}
          className="rounded-xl border border-destructive/30 bg-card p-3.5 shadow-lg"
        >
          <div className="flex items-center gap-2">
            <BellRing className="h-4 w-4 text-destructive" />
            <span className="text-sm font-semibold">
              {a.target === "duty_nurse" ? "The duty nurse is needed" : "The front desk is needed"}
            </span>
            <UrgencyBadge urgency={a.urgency} />
            <button
              className="ml-auto text-muted-foreground hover:text-foreground"
              aria-label="Dismiss"
              onClick={() => setAlerts((x) => x.filter((y) => y !== a))}
            >
              <X className="h-4 w-4" />
            </button>
          </div>
          <p className="mt-1 line-clamp-3 text-sm">{a.summary}</p>
          <div className="mt-2 flex items-center gap-3 text-xs">
            <Link
              href={`/dashboard/nurse#${a.escalation_id}`}
              className="font-medium text-primary hover:underline"
            >
              Open the case
            </Link>
            {a.call_id && (
              <Link href={`/dashboard/calls/${a.call_id}`} className="text-primary hover:underline">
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
