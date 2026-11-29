"use client";

import dynamic from "next/dynamic";
import { useContext, useEffect, useState } from "react";
import { Phone } from "lucide-react";
import { KeyNotSetBanner } from "@/components/KeyNotSetBanner";
import { VoiceLoadingBanner } from "@/components/VoiceLoadingBanner";
import { LangSwitch } from "@/components/LangSwitch";
import { Button } from "@/components/ui/button";
import { Card, CardContent } from "@/components/ui/card";
import { LIVEKIT_URL, api } from "@/lib/api";
import { LangContext, useT } from "@/lib/i18n";
import type { WhatsAppThread } from "@/lib/types";

// livekit-client touches browser APIs; load it on the client only.
const CallRoom = dynamic(() => import("@/components/CallRoom"), { ssr: false });

export default function CallPage() {
  const t = useT();
  const { lang } = useContext(LangContext);
  const [session, setSession] = useState<{ token: string; room: string } | null>(null);
  const [error, setError] = useState<string | null>(null);
  const [busy, setBusy] = useState(false);
  // Demo caller ID: which seeded number the call comes "from" (masked), or unknown.
  const [callers, setCallers] = useState<WhatsAppThread[]>([]);
  const [caller, setCaller] = useState<string>("");

  useEffect(() => {
    api
      .waThreads()
      .then((t) => {
        setCallers(t);
        setCaller((c) => c || (t.find((x) => x.patient_id === "pat_ravi")?.patient_id ?? ""));
      })
      .catch(() => {});
  }, []);

  const start = async () => {
    setBusy(true);
    setError(null);
    try {
      const r = await api.livekitToken(lang, caller || null);
      setSession({ token: r.token, room: r.room });
    } catch (e) {
      setError(String(e));
    } finally {
      setBusy(false);
    }
  };

  return (
    <div className="mx-auto max-w-md space-y-4">
      <div className="text-center">
        <h1 className="text-xl font-semibold">{t("call_hospital")}</h1>
        <p className="text-sm text-muted-foreground">
          Browser call over WebRTC (LiveKit). In production this is a phone number.
        </p>
      </div>
      <VoiceLoadingBanner />
      <KeyNotSetBanner keys={["LLM"]} />
      <Card>
        <CardContent className="space-y-5 p-6">
          <div className="flex items-center justify-between">
            <span className="text-sm text-muted-foreground">{t("language")}</span>
            <LangSwitch />
          </div>
          <label className="flex items-center justify-between gap-3">
            <span className="text-sm text-muted-foreground">{t("calling_from")}</span>
            <select
              value={caller}
              disabled={!!session}
              onChange={(e) => setCaller(e.target.value)}
              className="rounded-md border border-border bg-card px-2 py-1.5 font-mono text-xs"
            >
              {callers.map((c) => (
                <option key={c.patient_id} value={c.patient_id}>
                  {c.name_masked} · {c.phone_masked}
                </option>
              ))}
              <option value="">{t("unknown_number")}</option>
            </select>
          </label>
          {session ? (
            <>
              <p className="text-center font-mono text-[11px] text-muted-foreground">
                room {session.room}
              </p>
              <CallRoom
                token={session.token}
                serverUrl={LIVEKIT_URL}
                onEnd={() => setSession(null)}
              />
            </>
          ) : (
            <Button size="lg" className="h-16 w-full text-lg" onClick={start} disabled={busy}>
              <Phone className="h-5 w-5" /> {busy ? t("connecting") : t("call_hospital")}
            </Button>
          )}
          {error && <p className="text-sm text-destructive">{error}</p>}
        </CardContent>
      </Card>
    </div>
  );
}
