"use client";

import { MessageSquareText } from "lucide-react";
import { useEffect, useState } from "react";
import { api } from "@/lib/api";
import { useNow } from "@/lib/hooks";
import type { DemoCode } from "@/lib/types";

const POLL_MS = 2000;

/**
 * The phone's SMS, for the demo: no real SMS is sent, so the code that proves a phone number is
 * shown here. The caller reads it out or types it on the keypad. Empty (and hidden) with a real
 * SMS provider.
 */
export function DemoCodes({ callId }: { callId?: string }) {
  const [codes, setCodes] = useState<DemoCode[]>([]);
  const now = useNow(1000);

  useEffect(() => {
    let on = true;
    const load = () =>
      api
        .demoCodes(callId)
        .then((c) => on && setCodes(c))
        .catch(() => undefined); // the panel is a demo aid: never an error on the page
    load();
    const t = setInterval(load, POLL_MS);
    return () => {
      on = false;
      clearInterval(t);
    };
  }, [callId]);

  const open = codes.filter((c) => new Date(c.expires_at).getTime() > now);
  if (open.length === 0) return null;
  return (
    <section
      aria-label="Demo SMS"
      aria-live="polite"
      className="rounded-xl border border-dashed border-primary/40 bg-accent px-4 py-3"
    >
      <p className="flex items-center gap-2 text-sm font-semibold">
        <MessageSquareText className="h-4 w-4 text-primary" /> Demo SMS
        <span className="text-xs font-normal text-muted-foreground">
          This demo sends no real SMS, so the code is shown here.
        </span>
      </p>
      <ul className="mt-2 space-y-1.5">
        {open.map((c) => {
          const left = Math.max(0, Math.round((new Date(c.expires_at).getTime() - now) / 1000));
          return (
            <li key={c.id} className="flex flex-wrap items-baseline gap-x-4 gap-y-1">
              <span className="font-mono text-2xl font-semibold tabular-nums tracking-[0.2em]">
                {c.code.slice(0, 3)} {c.code.slice(3)}
              </span>
              <span className="text-sm text-muted-foreground">
                to the phone ending {c.to_last4} · works for {Math.floor(left / 60)}:
                {String(left % 60).padStart(2, "0")} more
              </span>
            </li>
          );
        })}
      </ul>
    </section>
  );
}
