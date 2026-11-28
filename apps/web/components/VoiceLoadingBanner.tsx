"use client";

import { Loader2, MicOff } from "lucide-react";
import { useStatus } from "./StatusProvider";

/**
 * Local speech models (Whisper + MMS-TTS) download on first start. Until the speech
 * service reports "ready", show this instead of an error. Speech needs no API key.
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
      className="flex items-start gap-3 rounded-lg border border-primary/30 bg-accent p-3 text-sm"
    >
      {down ? (
        <MicOff className="mt-0.5 h-4 w-4 shrink-0 text-muted-foreground" />
      ) : (
        <Loader2 className="mt-0.5 h-4 w-4 shrink-0 animate-spin text-primary" />
      )}
      <div>
        <p className="font-medium">
          {down ? "Voice service not reachable" : "Voice models loading…"}
        </p>
        <p className="text-muted-foreground">
          {down
            ? "The speech container is starting. Calls connect, but Anshin can't hear or speak yet."
            : "First start downloads the local speech models (a few minutes). Calls will work as soon as this goes away."}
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
