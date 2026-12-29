"use client";

import dynamic from "next/dynamic";
import Link from "next/link";
import { useContext, useEffect, useState } from "react";
import { ArrowUpRight, Loader2, Phone } from "lucide-react";
import { DemoCodes } from "@/components/DemoCodes";
import { DemoCues } from "@/components/DemoCues";
import { KeyNotSetBanner } from "@/components/KeyNotSetBanner";
import { LogoMark } from "@/components/Logo";
import { LangSwitch } from "@/components/LangSwitch";
import { useStatus } from "@/components/StatusProvider";
import { VoiceLoadingBanner } from "@/components/VoiceLoadingBanner";
import { PhoneFrame } from "@/components/patient/ui";
import { LIVEKIT_URL, api } from "@/lib/api";
import { CALL_SCENARIOS } from "@/lib/demo";
import { useClinicName } from "@/lib/hooks";
import { LangContext, useT } from "@/lib/i18n";
import type { WhatsAppThread } from "@/lib/types";
import { cn } from "@/lib/utils";

// livekit-client touches browser APIs; load it on the client only.
const CallRoom = dynamic(() => import("@/components/CallRoom"), { ssr: false });

/**
 * Who is calling. "Your own phone" is you, a person the hospital does not know yet. The others
 * are seeded demo patients (first names are demo data); picking one stands for caller ID.
 */
const CALLERS: { id: string; name: string; note: string }[] = [
  { id: "", name: "Your own phone", note: "Register as yourself" },
  { id: "pat_ravi", name: "Ravi", note: "Lakshmi's son" },
  { id: "pat_farhan", name: "Farhan", note: "Visit booked" },
  { id: "pat_asha", name: "Asha", note: "Last booking failed" },
  { id: "pat_mohan", name: "Mohan", note: "No visit yet" },
];

function IdleScreen({
  hospital,
  callerLabel,
  busy,
  onCall,
  error,
}: {
  hospital: string;
  callerLabel: string;
  busy: boolean;
  onCall: () => void;
  error: string | null;
}) {
  const t = useT();
  const { status } = useStatus();
  const speech = status?.services.speech.status;
  return (
    <div className="flex flex-1 flex-col items-center px-6 pb-14 pt-16 text-white">
      <LogoMark className="h-24 w-24 text-[#2a7aa0]" />
      <p className="mt-4 text-center text-[26px] font-semibold">{hospital}</p>
      <p className="text-[15px] text-white/60">080-0000-0000</p>
      <p className="mt-6 rounded-full bg-white/10 px-3 py-1 text-[13px] text-white/80">
        {t("calling_from")}: {callerLabel}
      </p>
      {speech === "loading" && (
        <p className="mt-4 flex items-center gap-2 text-sm text-white/70">
          <Loader2 className="h-4 w-4 animate-spin" /> {t("voice_loading")}
        </p>
      )}
      <div className="mt-auto flex flex-col items-center gap-2">
        <button
          onClick={onCall}
          disabled={busy}
          aria-label={t("call_hospital")}
          className="grid h-[76px] w-[76px] place-items-center rounded-full bg-[#34c759] text-white shadow-[0_12px_30px_-8px_rgba(52,199,89,0.65)] transition-transform active:scale-95 disabled:opacity-60"
        >
          {busy ? <Loader2 className="h-8 w-8 animate-spin" /> : <Phone className="h-8 w-8" />}
        </button>
        <span className="text-sm text-white/80">{busy ? t("connecting") : t("call_hospital")}</span>
        {error && <p className="mt-2 max-w-[260px] text-center text-xs text-[#ff8a80]">{error}</p>}
      </div>
    </div>
  );
}

export default function CallPage() {
  const t = useT();
  const hospital = useClinicName() ?? t("hospital_name");
  const { lang } = useContext(LangContext);
  const [session, setSession] = useState<{
    token: string;
    room: string;
    url: string | null;
  } | null>(null);
  const [error, setError] = useState<string | null>(null);
  const [busy, setBusy] = useState(false);
  const [threads, setThreads] = useState<WhatsAppThread[]>([]);
  const [caller, setCaller] = useState<string>("");

  useEffect(() => {
    api
      .waThreads()
      .then(setThreads)
      .catch(() => {});
  }, []);

  const phoneOf = (id: string) => threads.find((x) => x.patient_id === id)?.phone_masked;
  const chosen = CALLERS.find((c) => c.id === caller) ?? CALLERS[0];
  const callerLabel = chosen.id
    ? `${chosen.name} ${phoneOf(chosen.id) ?? ""}`.trim()
    : t("own_phone");

  const start = async () => {
    setBusy(true);
    setError(null);
    try {
      const r = await api.livekitToken(lang, caller || null);
      setSession({ token: r.token, room: r.room, url: r.url });
    } catch {
      setError("Couldn't start the call. Is the stack running? Try docker compose ps.");
    } finally {
      setBusy(false);
    }
  };

  return (
    // Same layout as WhatsApp: controls | the phone | things to try (stacked on a phone).
    <div className="grid items-start gap-6 lg:grid-cols-[minmax(0,1fr)_393px] lg:gap-10 xl:grid-cols-[320px_393px_minmax(0,1fr)]">
      <aside className="min-w-0 space-y-5">
        <div>
          <h1 className="text-2xl font-semibold tracking-tight">Call the hospital</h1>
          <p className="mt-1 text-sm text-muted-foreground">
            A browser call stands in for the hospital&apos;s phone line. Speak in Kannada, Hindi or
            English. Watch it live on the{" "}
            <Link href="/dashboard" className="font-medium text-primary hover:underline">
              front desk
            </Link>
            .
          </p>
        </div>

        <VoiceLoadingBanner />
        <KeyNotSetBanner keys={["SARVAM", "LLM"]} />
        {session && <DemoCodes callId={session.room} />}

        <div className="space-y-3 rounded-xl border border-border bg-card p-4">
          <div>
            <p className="mb-1.5 text-xs font-medium text-muted-foreground">Calling as</p>
            <div className="grid gap-1">
              {CALLERS.map((c) => (
                <button
                  key={c.id || "own"}
                  type="button"
                  disabled={!!session}
                  onClick={() => setCaller(c.id)}
                  aria-pressed={caller === c.id}
                  className={cn(
                    "flex items-center justify-between rounded-lg px-3 py-2 text-left text-sm transition-colors disabled:cursor-not-allowed",
                    caller === c.id ? "bg-accent text-foreground" : "hover:bg-muted",
                  )}
                >
                  <span>
                    <span className="font-medium">{c.name}</span>{" "}
                    <span className="text-muted-foreground">· {c.note}</span>
                  </span>
                  {c.id && (
                    <span className="font-mono text-[11px] text-muted-foreground">
                      {phoneOf(c.id)}
                    </span>
                  )}
                </button>
              ))}
            </div>
          </div>
          <div className="flex items-center justify-between border-t border-border pt-3">
            <span className="text-xs font-medium text-muted-foreground">
              {session ? "Switch language (keys 1, 2, 3)" : "Language"}
            </span>
            {session ? (
              <span className="text-xs text-muted-foreground">use the buttons on the phone</span>
            ) : (
              <LangSwitch />
            )}
          </div>
        </div>
      </aside>

      <div className="flex flex-col items-center lg:row-span-2 xl:row-span-1">
        <PhoneFrame tone="dark">
          {session ? (
            <CallRoom
              token={session.token}
              serverUrl={session.url ?? LIVEKIT_URL}
              onEnd={() => setSession(null)}
              title={hospital}
            />
          ) : (
            <IdleScreen
              hospital={hospital}
              callerLabel={callerLabel}
              busy={busy}
              onCall={start}
              error={error}
            />
          )}
        </PhoneFrame>
      </div>

      <div className="min-w-0 space-y-3">
        <DemoCues
          scenarios={CALL_SCENARIOS}
          lang={lang}
          onPick={session ? undefined : (s) => s.as !== undefined && setCaller(s.as)}
          footer={
            <>
              Keys work at any time: <b>1</b> ಕನ್ನಡ, <b>2</b> हिंदी, <b>3</b> English, and <b>0</b>{" "}
              for a person. When Anshin asks for a code, type it on the keypad or say it. Say dates
              as numbers, the way you&apos;d read them off a form.
            </>
          }
        />
        <Link
          href="/whatsapp"
          className="inline-flex items-center gap-1 text-sm font-medium text-primary hover:underline"
        >
          After the call, check the patient&apos;s WhatsApp <ArrowUpRight className="h-3.5 w-3.5" />
        </Link>
      </div>
    </div>
  );
}
