"use client";

import Link from "next/link";
import { KeyRound, ServerCrash } from "lucide-react";
import { useStatus } from "./StatusProvider";
import type { KeyName } from "@/lib/types";
import { cn } from "@/lib/utils";

/**
 * Shows "Key not set: <NAME>" for every listed key that is missing, with what the demo does
 * instead. Renders nothing when all keys are set. Features degrade; nothing crashes.
 */
export function KeyNotSetBanner({ keys, className }: { keys: KeyName[]; className?: string }) {
  const { status, apiDown } = useStatus();
  if (apiDown) {
    return (
      <div
        className={cn(
          "flex items-start gap-3 rounded-xl border border-destructive/25 bg-destructive-soft px-4 py-3 text-sm",
          className,
        )}
      >
        <ServerCrash className="mt-0.5 h-4 w-4 shrink-0 text-destructive" />
        <div>
          <p className="font-medium text-destructive">Can&apos;t reach the API</p>
          <p className="text-muted-foreground">
            Check that the <code>api</code> container is running: <code>docker compose ps</code>.
          </p>
        </div>
      </div>
    );
  }
  if (!status) return null;
  const missing = keys.map((k) => status.keys[k]).filter((k) => k && !k.set);
  if (missing.length === 0) return null;
  const what = (name: string, fallback: string) =>
    name === "LLM"
      ? status.llm.demo_script
        ? "The demo script answers for now: booking, moving a visit, tokens and OPD timings."
        : "Calls connect, but Anshin can only listen."
      : name === "WHATSAPP"
        ? "Messages go to this simulator instead of real WhatsApp."
        : `${fallback}.`;
  return (
    <div
      role="status"
      className={cn(
        "flex items-start gap-3 rounded-xl border border-warning/30 bg-warning-soft px-4 py-2.5 text-[13px] text-warning-foreground",
        className,
      )}
    >
      <KeyRound className="mt-0.5 h-4 w-4 shrink-0" aria-hidden />
      <ul className="min-w-0 space-y-0.5">
        {missing.map((k) => (
          <li key={k.name}>
            <span className="font-semibold">Key not set: {k.name}.</span> {what(k.name, k.fallback)}{" "}
            <span className="opacity-80">
              Add <code className="whitespace-nowrap bg-white/60">{k.env.join(" + ")}</code> to{" "}
              <code className="bg-white/60">.env</code> to switch it on.
            </span>
          </li>
        ))}
      </ul>
    </div>
  );
}

/** One quiet pill in the header: is the LLM connected, or is the demo script answering? */
export function SystemPill() {
  const { status, apiDown } = useStatus();
  if (apiDown)
    return (
      <Link
        href="/dev?tab=system"
        className="inline-flex items-center gap-1.5 rounded-full bg-destructive-soft px-2.5 py-1 text-xs font-medium text-destructive"
      >
        <span className="h-1.5 w-1.5 rounded-full bg-destructive" /> API unreachable
      </Link>
    );
  if (!status) return null;
  const llm = status.keys.LLM;
  const title = Object.values(status.keys)
    .map((k) => (k.set ? `${k.name}: set` : `Key not set: ${k.name} (${k.env.join(", ")})`))
    .join("\n");
  return (
    <Link
      href="/dev?tab=system"
      title={title}
      className={cn(
        "inline-flex items-center gap-1.5 whitespace-nowrap rounded-full px-2 py-2 text-xs font-medium sm:px-2.5 sm:py-1",
        llm.set ? "bg-success-soft text-success" : "bg-warning-soft text-warning-foreground",
      )}
    >
      <span
        className={cn(
          "h-2 w-2 rounded-full sm:h-1.5 sm:w-1.5",
          llm.set ? "bg-success" : "bg-warning",
        )}
      />
      {/* On a phone the pill is only its dot; each page's own banner says "Key not set". */}
      <span className="sr-only sm:not-sr-only">
        {llm.set
          ? `LLM connected · ${status.llm.model}`
          : status.llm.demo_script
            ? "Key not set: LLM · demo script on"
            : "Key not set: LLM"}
      </span>
    </Link>
  );
}
