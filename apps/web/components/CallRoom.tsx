"use client";

import "@livekit/components-styles";
import {
  LiveKitRoom,
  RoomAudioRenderer,
  useConnectionState,
  useLocalParticipant,
  useRemoteParticipants,
  useRoomContext,
  useSpeakingParticipants,
} from "@livekit/components-react";
import { ConnectionState, RoomEvent, type RemoteParticipant } from "livekit-client";
import { Loader2, Mic, MicOff, PhoneOff } from "lucide-react";
import { useEffect, useRef, useState } from "react";
import { Button } from "./ui/button";
import { useT } from "@/lib/i18n";
import type { AgentStatusMessage, CaptionMessage } from "@/lib/types";
import { cn } from "@/lib/utils";

// Data topics: docs/CONTRACTS.md "Agent <-> browser (LiveKit)".
const DTMF_TOPIC = "dtmf";
const CAPTIONS_TOPIC = "captions";
const STATUS_TOPIC = "agent_status";
const KEYS = ["1", "2", "3", "4", "5", "6", "7", "8", "9", "*", "0", "#"];
const NATIVE: Record<string, string> = { kn: "ಕನ್ನಡ", hi: "हिंदी", en: "English" };

type Line = { id: number; speaker: CaptionMessage["speaker"]; text: string };

function useCallData() {
  const room = useRoomContext();
  const [lines, setLines] = useState<Line[]>([]);
  const [partial, setPartial] = useState<string | null>(null);
  const [status, setStatus] = useState<AgentStatusMessage | null>(null);
  const seq = useRef(0);

  useEffect(() => {
    const decoder = new TextDecoder();
    const onData = (payload: Uint8Array, _p?: RemoteParticipant, _k?: unknown, topic?: string) => {
      let msg: unknown;
      try {
        msg = JSON.parse(decoder.decode(payload));
      } catch {
        return;
      }
      if (topic === CAPTIONS_TOPIC) {
        const c = msg as CaptionMessage;
        if (!c.final) {
          if (c.speaker === "caller") setPartial(c.text);
          return;
        }
        if (c.speaker === "caller") setPartial(null);
        if (c.text.trim())
          setLines((prev) => [
            ...prev.slice(-30),
            { id: ++seq.current, speaker: c.speaker, text: c.text },
          ]);
      } else if (topic === STATUS_TOPIC) {
        setStatus(msg as AgentStatusMessage);
      }
    };
    room.on(RoomEvent.DataReceived, onData);
    return () => {
      room.off(RoomEvent.DataReceived, onData);
    };
  }, [room]);

  return { lines, partial, status };
}

function InCall({ onHangUp }: { onHangUp: () => void }) {
  const t = useT();
  const room = useRoomContext();
  const state = useConnectionState();
  const remotes = useRemoteParticipants();
  const speaking = useSpeakingParticipants();
  const { localParticipant, isMicrophoneEnabled } = useLocalParticipant();
  const [pressed, setPressed] = useState("");
  const { lines, partial, status } = useCallData();
  const bottom = useRef<HTMLDivElement>(null);

  useEffect(() => {
    const pane = bottom.current?.parentElement;
    if (pane) pane.scrollTop = pane.scrollHeight;
  }, [lines, partial]);

  const press = async (digit: string) => {
    setPressed((p) => (p + digit).slice(-12));
    await room.localParticipant.publishData(new TextEncoder().encode(JSON.stringify({ digit })), {
      reliable: true,
      topic: DTMF_TOPIC,
    });
  };

  const agentHere = remotes.some((p) => p.isAgent || p.identity.startsWith("agent"));
  const agentSpeaking = speaking.some((p) => p.identity !== localParticipant.identity);
  const youSpeaking = speaking.some((p) => p.identity === localParticipant.identity);
  const voiceLoading = status?.voice === "loading";

  return (
    <div className="space-y-5">
      <div className="space-y-1 text-center">
        <p className="text-sm font-medium">
          {state === ConnectionState.Connected ? t("connected") : t("connecting")}
        </p>
        <p className="text-xs text-muted-foreground">
          {agentHere ? t("agent_here") : t("waiting_agent")}
          {status?.lang_locked && status.lang && (
            <span className="ml-2 rounded-full bg-accent px-2 py-0.5 text-[11px] text-primary">
              {t("lang_locked", { lang: NATIVE[status.lang] ?? status.lang })}
            </span>
          )}
        </p>
      </div>

      {voiceLoading && (
        <p className="flex items-center justify-center gap-2 rounded-md bg-accent p-2 text-sm">
          <Loader2 className="h-4 w-4 animate-spin text-primary" /> {t("voice_loading")}
        </p>
      )}

      <div
        aria-live="polite"
        className={cn(
          "flex h-10 items-center justify-center gap-3 rounded-full text-sm font-medium transition-colors",
          agentSpeaking
            ? "bg-primary text-primary-foreground"
            : youSpeaking
              ? "bg-[#d9fdd3] text-foreground"
              : "bg-muted text-muted-foreground",
        )}
      >
        <span className="flex h-4 items-end gap-0.5">
          {[0, 1, 2, 3].map((i) => (
            <span
              key={i}
              className={cn(
                "w-1 rounded-full bg-current",
                agentSpeaking || youSpeaking ? "animate-pulse" : "",
              )}
              style={{
                height: agentSpeaking || youSpeaking ? `${[60, 100, 45, 80][i]}%` : "25%",
                animationDelay: `${i * 120}ms`,
              }}
            />
          ))}
        </span>
        {agentSpeaking ? t("agent_speaking") : youSpeaking ? t("you_speaking") : t("listening")}
      </div>

      <div>
        <p className="mb-1 text-xs font-medium text-muted-foreground">{t("captions")}</p>
        <div className="h-48 space-y-1.5 overflow-y-auto rounded-md border border-border bg-muted/30 p-2 text-sm">
          {lines.map((l) => (
            <div
              key={l.id}
              className={cn("flex", l.speaker === "caller" ? "justify-end" : "justify-start")}
            >
              <span
                className={cn(
                  "max-w-[85%] rounded-lg px-2.5 py-1",
                  l.speaker === "caller" ? "bg-[#d9fdd3]" : "bg-card shadow-sm",
                )}
              >
                <span className="block text-[10px] text-muted-foreground">
                  {l.speaker === "caller" ? t("you") : "Anshin"}
                </span>
                {l.text}
              </span>
            </div>
          ))}
          {partial && (
            <div className="flex justify-end">
              <span className="max-w-[85%] rounded-lg bg-[#d9fdd3]/60 px-2.5 py-1 italic text-muted-foreground">
                {partial}…
              </span>
            </div>
          )}
          <div ref={bottom} />
        </div>
      </div>

      <div>
        <p className="mb-2 text-center text-xs text-muted-foreground">
          {t("keypad")} · {t("keypad_hint")}
        </p>
        <div className="mx-auto mb-2 h-6 text-center font-mono text-lg tracking-widest">
          {pressed}
        </div>
        <div className="mx-auto grid max-w-[240px] grid-cols-3 gap-2">
          {KEYS.map((k) => (
            <button
              key={k}
              onClick={() => press(k)}
              className="h-14 rounded-full border border-border bg-card text-xl font-medium hover:bg-muted active:bg-accent"
            >
              {k}
            </button>
          ))}
        </div>
      </div>

      <div className="flex justify-center gap-3">
        <Button
          variant="outline"
          size="lg"
          onClick={() => localParticipant.setMicrophoneEnabled(!isMicrophoneEnabled)}
        >
          {isMicrophoneEnabled ? <Mic className="h-4 w-4" /> : <MicOff className="h-4 w-4" />}
        </Button>
        <Button variant="destructive" size="lg" onClick={onHangUp}>
          <PhoneOff className="h-4 w-4" /> {t("hang_up")}
        </Button>
      </div>
      <RoomAudioRenderer />
    </div>
  );
}

export default function CallRoom({
  token,
  serverUrl,
  onEnd,
}: {
  token: string;
  serverUrl: string;
  onEnd: () => void;
}) {
  return (
    <LiveKitRoom
      token={token}
      serverUrl={serverUrl}
      connect
      audio
      video={false}
      onDisconnected={onEnd}
      onError={(e) => console.error("LiveKit", e)}
    >
      <InCall onHangUp={onEnd} />
    </LiveKitRoom>
  );
}
