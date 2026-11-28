"use client";

import { KeyRound, ServerCrash } from "lucide-react";
import { useStatus } from "./StatusProvider";
import type { KeyName } from "@/lib/types";

/**
 * Shows "Key not set: <NAME>" for every listed key that is missing. Renders nothing when
 * all keys are set. Features degrade; nothing crashes (hard requirement #3).
 */
export function KeyNotSetBanner({ keys }: { keys: KeyName[] }) {
  const { status, apiDown } = useStatus();
  if (apiDown) {
    return (
      <div className="flex items-start gap-3 rounded-lg border border-destructive/30 bg-destructive/5 p-3 text-sm">
        <ServerCrash className="mt-0.5 h-4 w-4 text-destructive" />
        <div>
          <p className="font-medium text-destructive">API unreachable</p>
          <p className="text-muted-foreground">
            Is the <code>api</code> container running? Try <code>docker compose ps</code>.
          </p>
        </div>
      </div>
    );
  }
  if (!status) return null;
  const missing = keys.map((k) => status.keys[k]).filter((k) => k && !k.set);
  if (missing.length === 0) return null;
  return (
    <div className="space-y-2">
      {missing.map((k) => (
        <div
          key={k.name}
          role="status"
          className="flex items-start gap-3 rounded-lg border border-warning/40 bg-warning/10 p-3 text-sm"
        >
          <KeyRound className="mt-0.5 h-4 w-4 shrink-0 text-[hsl(32_80%_38%)]" />
          <div>
            <p className="font-medium">
              Key not set: {k.name}{" "}
              <span className="font-mono text-xs text-muted-foreground">({k.env.join(" + ")})</span>
            </p>
            <p className="text-muted-foreground">
              {k.feature} is off. {k.fallback}. Add the key to <code>.env</code> and run{" "}
              <code>docker compose up -d</code>.
            </p>
          </div>
        </div>
      ))}
    </div>
  );
}

/** Compact set / not set chips for the header. */
export function KeyStatusChips() {
  const { status, apiDown } = useStatus();
  if (apiDown) return <span className="text-xs font-medium text-destructive">API down</span>;
  if (!status) return null;
  return (
    <div className="flex flex-wrap items-center gap-1.5">
      {Object.values(status.keys).map((k) => (
        <span
          key={k.name}
          title={k.set ? `${k.name} key set` : `Key not set: ${k.env.join(", ")}`}
          className={
            "inline-flex items-center gap-1 rounded-full px-2 py-0.5 text-[11px] font-medium " +
            (k.set ? "bg-success/15 text-success" : "bg-warning/20 text-[hsl(32_80%_32%)]")
          }
        >
          <span className={"h-1.5 w-1.5 rounded-full " + (k.set ? "bg-success" : "bg-warning")} />
          {k.name}: {k.set ? "set" : "not set"}
        </span>
      ))}
    </div>
  );
}
