"use client";

import {
  LiveKitRoom,
  RoomAudioRenderer,
  useConnectionState,
  useLocalParticipant,
  useRemoteParticipants,
  useSpeakingParticipants,
} from "@livekit/components-react";
import { ConnectionState } from "livekit-client";
import { Mic, MicOff, PhoneOff } from "lucide-react";
import { Button } from "./ui/button";

/** Staff side of a live call (J3.1). When staff join, Anshin hands over and goes silent. */
function InRoom({ onLeave }: { onLeave: () => void }) {
  const state = useConnectionState();
  const remotes = useRemoteParticipants();
  const speaking = useSpeakingParticipants();
  const { localParticipant, isMicrophoneEnabled } = useLocalParticipant();
  const caller = remotes.find((p) => p.identity.startsWith("caller"));
  const callerSpeaking = speaking.some((p) => p.identity === caller?.identity);

  return (
    <div className="flex flex-wrap items-center gap-3 rounded-md border border-destructive/40 bg-destructive/5 p-3 text-sm">
      <span
        className={`h-2.5 w-2.5 rounded-full ${callerSpeaking ? "animate-pulse bg-destructive" : "bg-success"}`}
      />
      <span className="font-medium">
        {state !== ConnectionState.Connected
          ? "Connecting…"
          : caller
            ? callerSpeaking
              ? "Caller is speaking"
              : "On the call with the caller · Anshin is silent"
            : "The caller has left the call"}
      </span>
      <div className="ml-auto flex gap-2">
        <Button
          size="sm"
          variant="outline"
          onClick={() => localParticipant.setMicrophoneEnabled(!isMicrophoneEnabled)}
        >
          {isMicrophoneEnabled ? <Mic className="h-4 w-4" /> : <MicOff className="h-4 w-4" />}
        </Button>
        <Button size="sm" variant="destructive" onClick={onLeave}>
          <PhoneOff className="h-4 w-4" /> Leave
        </Button>
      </div>
      <RoomAudioRenderer />
    </div>
  );
}

export default function StaffCallRoom({
  token,
  serverUrl,
  onLeave,
}: {
  token: string;
  serverUrl: string;
  onLeave: () => void;
}) {
  return (
    <LiveKitRoom
      token={token}
      serverUrl={serverUrl}
      connect
      audio
      video={false}
      onDisconnected={onLeave}
      onError={(e) => console.error("LiveKit", e)}
    >
      <InRoom onLeave={onLeave} />
    </LiveKitRoom>
  );
}
