"use client";

import { useCallback, useEffect, useMemo, useState } from "react";
import {
  ArrowRight,
  CalendarX2,
  Check,
  CloudOff,
  HeartHandshake,
  House,
  Loader2,
  Lock,
  MessageCircle,
  PhoneIncoming,
  RotateCw,
  type LucideIcon,
} from "lucide-react";
import { api } from "@/lib/api";
import { useT, type MessageKey } from "@/lib/i18n";
import { dayKey, dayNumber, month, time, weekday } from "@/lib/patient";
import type {
  Lang,
  PatientHome,
  PatientSlots,
  RescheduleError,
  RescheduleResponse,
} from "@/lib/types";
import { cn } from "@/lib/utils";
import { BigButton, Card, DateTile, IconTile, NavBar, type Tone } from "./ui";

type Appointment = NonNullable<PatientHome["appointment"]>;
type Slot = PatientSlots["slots"][number];

const ERROR: Record<RescheduleError, { icon: LucideIcon; t: Tone; text: MessageKey }> = {
  paused: { icon: HeartHandshake, t: "orange", text: "paused_body" },
  not_now: { icon: Lock, t: "orange", text: "err_not_now" },
  slot_taken: { icon: CalendarX2, t: "orange", text: "err_slot_taken" },
  callback: { icon: PhoneIncoming, t: "green", text: "err_callback" },
  unavailable: { icon: CloudOff, t: "red", text: "err_unavailable" },
};

function ErrorCard({ error }: { error: RescheduleError }) {
  const t = useT();
  const e = ERROR[error];
  return (
    <div aria-live="polite">
      <Card className="flex items-center gap-3">
        <IconTile icon={e.icon} t={e.t} />
        <p className="text-[15px] leading-snug text-ios-label">{t(e.text)}</p>
      </Card>
    </div>
  );
}

function Moved({
  appt,
  lang,
  whatsapp,
  onDone,
}: {
  appt: Appointment;
  lang: Lang;
  whatsapp: boolean;
  onDone: () => void;
}) {
  const t = useT();
  return (
    <div className="flex min-h-full flex-col items-center px-5 pb-8 pt-14 text-center">
      <span className="grid h-24 w-24 place-items-center rounded-full bg-ios-green text-white shadow-[0_12px_30px_-8px_rgba(52,199,89,0.6)]">
        <Check className="h-12 w-12" strokeWidth={3} />
      </span>
      <h2 className="mt-6 text-[26px] font-bold tracking-tight text-ios-label">
        {t("moved_title")}
      </h2>
      <Card className="mt-6 flex w-full items-center gap-4 text-left">
        <DateTile iso={appt.start} lang={lang} size="lg" />
        <div className="min-w-0">
          <p className="text-[28px] font-semibold tabular-nums text-ios-label">
            {time(appt.start, lang)}
          </p>
          <p className="truncate text-[15px] text-ios-label">{appt.doctor}</p>
          <p className="truncate text-[13px] text-ios-secondary">{appt.department}</p>
        </div>
      </Card>
      {whatsapp && (
        <p className="mt-4 flex items-center gap-2 text-[15px] text-ios-secondary">
          <IconTile icon={MessageCircle} t="green" size="sm" />
          {t("sent_whatsapp")}
        </p>
      )}
      <div className="mt-auto w-full pt-10">
        <BigButton icon={House} onClick={onDone}>
          {t("done")}
        </BigButton>
      </div>
    </div>
  );
}

/**
 * Reschedule (J5.1): pick a day, pick a time, confirm. The api runs the engine's
 * reschedule tool through its guards; the app only shows what code decided.
 */
export function Reschedule({
  patientId,
  appt,
  lang,
  onBack,
  onDone,
}: {
  patientId: string;
  appt: Appointment;
  lang: Lang;
  onBack: () => void;
  onDone: () => void;
}) {
  const t = useT();
  const [slots, setSlots] = useState<Slot[] | null>(null);
  const [loadFailed, setLoadFailed] = useState(false);
  const [day, setDay] = useState<string | null>(null);
  const [pick, setPick] = useState<Slot | null>(null);
  const [busy, setBusy] = useState(false);
  const [result, setResult] = useState<RescheduleResponse | null>(null);

  const loadSlots = useCallback(() => {
    setLoadFailed(false);
    api
      .patientSlots(patientId)
      .then((r) => {
        setSlots(r.slots);
        setDay((d) =>
          d && r.slots.some((s) => dayKey(s.start) === d)
            ? d
            : r.slots[0]
              ? dayKey(r.slots[0].start)
              : null,
        );
      })
      .catch(() => setLoadFailed(true));
  }, [patientId]);
  useEffect(loadSlots, [loadSlots]);

  const days = useMemo(() => {
    const seen = new Map<string, string>();
    for (const s of slots ?? []) if (!seen.has(dayKey(s.start))) seen.set(dayKey(s.start), s.start);
    return [...seen.entries()].map(([key, iso]) => ({ key, iso }));
  }, [slots]);
  const times = (slots ?? []).filter((s) => dayKey(s.start) === day);

  const confirm = async () => {
    if (!pick) return;
    setBusy(true);
    try {
      const r = await api.reschedule(patientId, appt.id, pick.id, lang);
      setResult(r);
      if (!r.ok && r.error === "slot_taken") {
        setPick(null);
        loadSlots();
      }
    } catch {
      setResult({ ok: false, error: "unavailable", appointment: null, confirmation_queued: false });
    } finally {
      setBusy(false);
    }
  };

  if (result?.ok && result.appointment)
    return (
      <Moved
        appt={result.appointment}
        lang={lang}
        whatsapp={result.confirmation_queued}
        onDone={onDone}
      />
    );

  return (
    <div className="flex min-h-full flex-col">
      <NavBar title={t("reschedule_title")} onBack={onBack} />
      <div className="flex-1 space-y-5 px-4 pb-6 pt-2">
        <Card className="flex items-center gap-4">
          <DateTile iso={appt.start} lang={lang} t="grey" />
          <div className="min-w-0">
            <p className="text-[13px] font-semibold uppercase tracking-wide text-ios-secondary">
              {t("now_label")}
            </p>
            <p className="text-[22px] font-semibold tabular-nums text-ios-label">
              {time(appt.start, lang)}
            </p>
            <p className="truncate text-[15px] text-ios-secondary">{appt.doctor}</p>
          </div>
        </Card>

        {result && !result.ok && result.error && <ErrorCard error={result.error} />}

        <section aria-label={t("pick_time")}>
          <h3 className="px-1 pb-2 text-[13px] font-semibold uppercase tracking-wide text-ios-secondary">
            {t("pick_time")}
          </h3>
          {!slots && !loadFailed && (
            <div className="grid h-32 place-items-center text-ios-tertiary">
              <Loader2 className="h-7 w-7 animate-spin" />
            </div>
          )}
          {loadFailed && (
            <div className="space-y-3">
              <ErrorCard error="unavailable" />
              <BigButton icon={RotateCw} variant="soft" onClick={loadSlots}>
                {t("try_again")}
              </BigButton>
            </div>
          )}
          {slots && slots.length === 0 && (
            <Card className="flex items-center gap-3">
              <IconTile icon={CalendarX2} t="grey" />
              <p className="text-[15px] text-ios-secondary">{t("no_slots")}</p>
            </Card>
          )}
          {days.length > 0 && (
            <>
              <div className="-mx-4 flex gap-2.5 overflow-x-auto px-4 pb-1">
                {days.map((d) => (
                  <button
                    key={d.key}
                    type="button"
                    aria-pressed={d.key === day}
                    onClick={() => {
                      setDay(d.key);
                      setPick(null);
                    }}
                    className={cn(
                      "flex w-[62px] shrink-0 flex-col items-center rounded-2xl py-2 transition-colors",
                      d.key === day ? "bg-ios-teal text-white" : "bg-white text-ios-label",
                    )}
                  >
                    <span className="text-[12px] font-semibold uppercase opacity-80">
                      {weekday(d.iso, lang)}
                    </span>
                    <span className="text-[24px] font-semibold tabular-nums leading-tight">
                      {dayNumber(d.iso)}
                    </span>
                    <span className="text-[11px] opacity-75">{month(d.iso, lang)}</span>
                  </button>
                ))}
              </div>
              <div className="mt-3 grid grid-cols-3 gap-2">
                {times.map((s) => (
                  <button
                    key={s.id}
                    type="button"
                    aria-pressed={pick?.id === s.id}
                    onClick={() => setPick(s)}
                    className={cn(
                      "h-12 rounded-xl text-[16px] font-semibold tabular-nums transition-colors",
                      pick?.id === s.id ? "bg-ios-teal text-white" : "bg-white text-ios-label",
                    )}
                  >
                    {time(s.start, lang)}
                  </button>
                ))}
              </div>
            </>
          )}
        </section>
      </div>

      {pick && (
        <div className="sticky bottom-0 border-t border-ios-separator bg-white/95 px-4 pb-6 pt-4 backdrop-blur-xl">
          <div className="mb-4 flex items-center justify-center gap-4">
            <div className="flex flex-col items-center gap-1">
              <DateTile iso={appt.start} lang={lang} t="grey" />
              <span className="text-[13px] tabular-nums text-ios-secondary line-through">
                {time(appt.start, lang)}
              </span>
            </div>
            <ArrowRight className="h-7 w-7 text-ios-teal" strokeWidth={2.4} />
            <div className="flex flex-col items-center gap-1">
              <DateTile iso={pick.start} lang={lang} />
              <span className="text-[15px] font-semibold tabular-nums text-ios-label">
                {time(pick.start, lang)}
              </span>
            </div>
          </div>
          <BigButton icon={Check} onClick={confirm} busy={busy}>
            {t("confirm")}
          </BigButton>
        </div>
      )}
    </div>
  );
}
