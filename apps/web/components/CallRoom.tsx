"use client";

import "@livekit/components-styles";
import {
  LiveKitRoom,
  RoomAudioRenderer,
  useConnectionState,
  useLocalParticipant,
  useRemoteParticipants,
  useRoomContext,
} from "@livekit/components-react";
import { ConnectionState } from "livekit-client";
import { Mic, MicOff, PhoneOff } from "lucide-react";
import { useState } from "react";
import { Button } from "./ui/button";
import { useT } from "@/lib/i18n";

const DTMF_TOPIC = "dtmf"; // services/agent/agent/keypad.py
const KEYS = ["1", "2", "3", "4", "5", "6", "7", "8", "9", "*", "0", "#"];

function InCall({ onHangUp }: { onHangUp: () => void }) {
  const t = useT();
  const room = useRoomContext();
  const state = useConnectionState();
  const remotes = useRemoteParticipants();
  const { localParticipant, isMicrophoneEnabled } = useLocalParticipant();
  const [pressed, setPressed] = useState("");

  const press = async (digit: string) => {
    setPressed((p) => (p + digit).slice(-12));
    await room.localParticipant.publishData(new TextEncoder().encode(JSON.stringify({ digit })), {
      reliable: true,
      topic: DTMF_TOPIC,
    });
  };

  const agentHere = remotes.some((p) => p.isAgent || p.identity.startsWith("agent"));

  return (
    <div className="space-y-5">
      <div className="text-center">
        <p className="text-sm font-medium">
          {state === ConnectionState.Connected ? t("connected") : t("connecting")}
        </p>
        <p className="mt-1 text-xs text-muted-foreground">
          {agentHere ? "Anshin is on the line." : "Waiting for Anshin to join…"}
        </p>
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
