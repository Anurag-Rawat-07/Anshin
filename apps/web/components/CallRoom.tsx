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
import { BellRing, Grid3x3, Loader2, Mic, MicOff, PhoneOff, X } from "lucide-react";
import { useContext, useEffect, useRef, useState } from "react";
import { LangContext, useT } from "@/lib/i18n";
import { useNow } from "@/lib/hooks";
import type {
  AgentStatusMessage,
  CaptionMessage,
  DtmfMessage,
  HandoffMessage,
  Lang,
} from "@/lib/types";
import { cn } from "@/lib/utils";

// Data topics: docs/CONTRACTS.md "Agent <-> browser (LiveKit)".
const DTMF_TOPIC = "dtmf";
const CAPTIONS_TOPIC = "captions";
const STATUS_TOPIC = "agent_status";
const HANDOFF_TOPIC = "handoff";
/** What the caller reads while people are being rung (B-07). */
const HANDOFF_TEXT = {
  ringing_nurse: "ringing_nurse",
  ringing_backup: "ringing_backup",
  late: "ringing_late",
  joined: "nurse_joined",
  closed: null,
} as const satisfies Record<HandoffMessage["state"], string | null>;
const KEYS = ["1", "2", "3", "4", "5", "6", "7", "8", "9", "*", "0", "#"];
const LANG_KEY: Record<Lang, string> = { kn: "1", hi: "2", en: "3" };
const LANG_BUTTONS: { lang: Lang; label: string }[] = [
  { lang: "kn", label: "ಕ" },
  { lang: "hi", label: "ह" },
  { lang: "en", label: "EN" },
];

type Line = { id: number; speaker: CaptionMessage["speaker"]; text: string };

function useCallData() {
  const room = useRoomContext();
  const [lines, setLines] = useState<Line[]>([]);
  const [partial, setPartial] = useState<string | null>(null);
  const [status, setStatus] = useState<AgentStatusMessage | null>(null);
  const [handoff, setHandoff] = useState<HandoffMessage["state"] | null>(null);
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
      } else if (topic === HANDOFF_TOPIC) {
        setHandoff((msg as HandoffMessage).state);
      }
    };
    room.on(RoomEvent.DataReceived, onData);
    return () => {
      room.off(RoomEvent.DataReceived, onData);
    };
  }, [room]);

  return { lines, partial, status, handoff };
}

function RoundButton({
  onClick,
  active,
  label,
  children,
}: {
  onClick: () => void;
  active?: boolean;
  label: string;
  children: React.ReactNode;
}) {
  return (
    <button onClick={onClick} className="flex flex-col items-center gap-1.5" aria-label={label}>
      <span
        className={cn(
          "grid h-[68px] w-[68px] place-items-center rounded-full transition-colors",
          active ? "bg-white text-[#0c1615]" : "bg-white/15 text-white hover:bg-white/25",
        )}
      >
        {children}
      </span>
      <span className="text-xs text-white/80">{label}</span>
    </button>
  );
}

function InCall({ onHangUp, title }: { onHangUp: () => void; title: string }) {
  const t = useT();
  const { lang, setLang } = useContext(LangContext);
  const room = useRoomContext();
  const state = useConnectionState();
  const remotes = useRemoteParticipants();
  const speaking = useSpeakingParticipants();
  const { localParticipant, isMicrophoneEnabled } = useLocalParticipant();
  const [pressed, setPressed] = useState("");
  const [keypad, setKeypad] = useState(false);
  const [since, setSince] = useState<number | null>(null);
  const now = useNow(1000);
  const { lines, partial, status, handoff } = useCallData();
  const bottom = useRef<HTMLDivElement>(null);

  useEffect(() => {
    if (state === ConnectionState.Connected && since === null) setSince(Date.now());
  }, [state, since]);
  useEffect(() => {
    const pane = bottom.current?.parentElement;
    if (pane) pane.scrollTop = pane.scrollHeight;
  }, [lines, partial]);
  // The page follows the call's language (set by a key press or the first words).
  useEffect(() => {
    if (status?.lang_locked && status.lang) setLang(status.lang);
  }, [status, setLang]);

  const send = (message: DtmfMessage) =>
    room.localParticipant.publishData(new TextEncoder().encode(JSON.stringify(message)), {
      reliable: true,
      topic: DTMF_TOPIC,
    });
  const press = (digit: string) => {
    setPressed((p) => (p + digit).slice(-12));
    void send({ digit });
  };
  const switchTo = (l: Lang) => {
    setLang(l);
    void send({ digit: LANG_KEY[l], language: true });
  };

  const agentHere = remotes.some((p) => p.isAgent || p.identity.startsWith("agent"));
  const agentSpeaking = speaking.some((p) => p.identity !== localParticipant.identity);
  const youSpeaking = speaking.some((p) => p.identity === localParticipant.identity);
  const voiceLoading = status?.voice === "loading";
  const secs = since ? Math.floor((now - since) / 1000) : 0;
  const timer = `${Math.floor(secs / 60)}:${String(secs % 60).padStart(2, "0")}`;

  const handoffText = handoff && HANDOFF_TEXT[handoff];
  const line =
    state !== ConnectionState.Connected
      ? t("connecting")
      : voiceLoading
        ? t("voice_loading")
        : !agentHere
          ? t("waiting_agent")
          : agentSpeaking
            ? t("agent_speaking")
            : youSpeaking
              ? t("you_speaking")
              : t("listening");

  return (
    <div className="flex min-h-0 flex-1 flex-col px-5 pb-8 text-white">
      <div className="pt-6 text-center">
        <p className="text-[26px] font-semibold leading-tight">{title}</p>
        <p className="mt-1 flex items-center justify-center gap-2 text-[15px] text-white/70">
          {since && <span className="tabular-nums">{timer}</span>}
          {since && <span aria-hidden>·</span>}
          <span aria-live="polite" className="inline-flex items-center gap-1.5">
            {(voiceLoading || state !== ConnectionState.Connected) && (
              <Loader2 className="h-3.5 w-3.5 animate-spin" />
            )}
            {agentSpeaking && (
              <span className="flex h-3 items-end gap-0.5" aria-hidden>
                {[60, 100, 45, 80].map((h, i) => (
                  <span
                    key={i}
                    className="w-0.5 animate-pulse rounded-full bg-[#5eead4]"
                    style={{ height: `${h}%`, animationDelay: `${i * 120}ms` }}
                  />
                ))}
              </span>
            )}
            {line}
          </span>
        </p>
        {handoffText && (
          <p
            role="status"
            className="mx-auto mt-3 flex w-fit items-center gap-2 rounded-2xl bg-white/15 px-4 py-2 text-[15px] font-medium"
          >
            <BellRing
              className={cn(
                "h-4 w-4 shrink-0",
                handoff === "joined" ? "text-[#5eead4]" : "motion-safe:animate-pulse",
              )}
            />
            {t(handoffText)}
          </p>
        )}
        <div className="mx-auto mt-3 inline-flex rounded-full bg-white/10 p-0.5" role="radiogroup">
          {LANG_BUTTONS.map((b) => (
            <button
              key={b.lang}
              role="radio"
              aria-checked={lang === b.lang}
              onClick={() => switchTo(b.lang)}
              className={cn(
                "min-w-10 rounded-full px-3 py-1 text-sm font-medium transition-colors",
                lang === b.lang ? "bg-white text-[#0c1615]" : "text-white/75 hover:text-white",
              )}
            >
              {b.label}
            </button>
          ))}
        </div>
      </div>

      {keypad ? (
        <div className="flex flex-1 flex-col justify-center">
          <p className="mb-4 h-8 text-center font-mono text-2xl tracking-[0.3em]">{pressed}</p>
          <div className="mx-auto grid grid-cols-3 gap-x-6 gap-y-3.5">
            {KEYS.map((k) => (
              <button
                key={k}
                onClick={() => press(k)}
                className="grid h-[68px] w-[68px] place-items-center rounded-full bg-white/15 text-[28px] font-light hover:bg-white/25 active:bg-white/40"
              >
                {k}
              </button>
            ))}
          </div>
          <p className="mt-4 text-center text-xs text-white/60">{t("keypad_hint")}</p>
        </div>
      ) : (
        <div className="mt-5 flex min-h-0 flex-1 flex-col">
          <div className="min-h-0 flex-1 space-y-2 overflow-y-auto pr-1 text-[15px] leading-snug">
            {lines.length === 0 && !partial && (
              <p className="pt-6 text-center text-sm text-white/50">{t("captions_hint")}</p>
            )}
            {lines.map((l) => (
              <div
                key={l.id}
                className={cn("flex", l.speaker === "caller" ? "justify-end" : "justify-start")}
              >
                <span
                  className={cn(
                    "max-w-[85%] rounded-2xl px-3 py-2",
                    l.speaker === "caller"
                      ? "rounded-br-md bg-[#1f6f93] text-white"
                      : "rounded-bl-md bg-white/10 text-white",
                  )}
                >
                  {l.text}
                </span>
              </div>
            ))}
            {partial && (
              <div className="flex justify-end">
                <span className="max-w-[85%] rounded-2xl rounded-br-md bg-[#1f6f93]/50 px-3 py-2 italic text-white/80">
                  {partial}…
                </span>
              </div>
            )}
            <div ref={bottom} />
          </div>
        </div>
      )}

      <div className="mt-5 flex justify-center gap-8">
        <RoundButton
          onClick={() => localParticipant.setMicrophoneEnabled(!isMicrophoneEnabled)}
          active={!isMicrophoneEnabled}
          label={isMicrophoneEnabled ? t("mute") : t("unmute")}
        >
          {isMicrophoneEnabled ? <Mic className="h-7 w-7" /> : <MicOff className="h-7 w-7" />}
        </RoundButton>
        <RoundButton
          onClick={() => setKeypad((k) => !k)}
          active={keypad}
          label={keypad ? t("hide_keypad") : t("keypad")}
        >
          {keypad ? <X className="h-7 w-7" /> : <Grid3x3 className="h-7 w-7" />}
        </RoundButton>
      </div>
      <button
        onClick={onHangUp}
        aria-label={t("hang_up")}
        className="mx-auto mt-6 grid h-[72px] w-[72px] place-items-center rounded-full bg-[#ff3b30] text-white shadow-lg transition-transform active:scale-95"
      >
        <PhoneOff className="h-8 w-8" />
      </button>
      <RoomAudioRenderer />
    </div>
  );
}

export default function CallRoom({
  token,
  serverUrl,
  onEnd,
  title,
}: {
  token: string;
  serverUrl: string;
  onEnd: () => void;
  title: string;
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
      className="flex min-h-0 flex-1 flex-col"
    >
      <InCall onHangUp={onEnd} title={title} />
    </LiveKitRoom>
  );
}
