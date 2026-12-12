"use client";

import { Loader2, MicOff } from "lucide-react";
import { useStatus } from "./StatusProvider";

/**
 * Shown until speech reports "ready". The local speech service was removed; task A-01
 * adds Sarvam, so until then the status is "down".
 */
export function VoiceLoadingBanner() {
  const { status } = useStatus();
  const speech = status?.services.speech;
  if (!speech || speech.status === "ready") return null;
  const down = speech.status === "down";
  const models = Object.entries(speech.models ?? {});
  return (
    <div
      role="status"
      className="flex items-start gap-3 rounded-xl border border-primary/20 bg-accent px-4 py-3 text-sm"
    >
      {down ? (
        <MicOff className="mt-0.5 h-4 w-4 shrink-0 text-muted-foreground" />
      ) : (
        <Loader2 className="mt-0.5 h-4 w-4 shrink-0 animate-spin text-primary" />
      )}
      <div>
        <p className="font-medium">{down ? "Speech is not set up yet" : "Voice models loading…"}</p>
        <p className="text-muted-foreground">
          {down
            ? "Calls connect, but Anshin can't hear or speak until Sarvam speech is added (task A-01 in plan.md)."
            : "The first start downloads the speech models, which takes a few minutes. Calls work as soon as this note goes away."}
        </p>
        {!down && models.length > 0 && (
          <ul className="mt-1 font-mono text-[11px] text-muted-foreground">
            {models.map(([name, state]) => (
              <li key={name}>
                {name}: {state.startsWith("error") ? "retrying" : state}
              </li>
            ))}
          </ul>
        )}
      </div>
    </div>
  );
}
