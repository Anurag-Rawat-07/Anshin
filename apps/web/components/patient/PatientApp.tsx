"use client";

import Link from "next/link";
import { useCallback, useContext, useEffect, useRef, useState } from "react";
import {
  CalendarClock,
  CalendarX2,
  Check,
  ChevronRight,
  ClipboardList,
  Clock,
  CloudOff,
  HeartHandshake,
  Hospital,
  House,
  Languages,
  Lock,
  Moon,
  Phone,
  PhoneIncoming,
  Pill,
  Stethoscope,
  Sun,
  Sunrise,
  Sunset,
  Ticket,
  X,
  type LucideIcon,
} from "lucide-react";
import { LangSwitch } from "@/components/LangSwitch";
import { api } from "@/lib/api";
import { LangContext, useT } from "@/lib/i18n";
import {
  TIMES_OF_DAY,
  daysFromToday,
  longDate,
  time,
  timeOfDay,
  type TimeOfDay,
} from "@/lib/patient";
import type { Lang, PatientHome } from "@/lib/types";
import { cn } from "@/lib/utils";
import { Reschedule } from "./Reschedule";
import { ActionTile, BigButton, Card, DateTile, IconTile, Sheet, TabBar, type Tab } from "./ui";

type Appointment = NonNullable<PatientHome["appointment"]>;
type Queue = NonNullable<PatientHome["queue"]>;

const POLL_MS = 15_000; // the token moves on the visit day

function LargeTitle({ children, kicker }: { children: React.ReactNode; kicker?: string }) {
  return (
    <header className="px-1 pb-1 pt-3">
      {kicker && (
        <p className="text-[13px] font-semibold uppercase tracking-wide text-ios-secondary">
          {kicker}
        </p>
      )}
      <h1 className="text-[32px] font-bold leading-tight tracking-tight text-ios-label">
        {children}
      </h1>
    </header>
  );
}

function useDayLabel() {
  const t = useT();
  return (iso: string) => {
    const d = daysFromToday(iso);
    return d === 0 ? t("today") : d === 1 ? t("tomorrow") : t("next_visit");
  };
}

/** Who is being seen, who waits, and where you are: readable without words. */
function QueueStrip({ q }: { q: Queue }) {
  const waiting = Math.max(0, q.ahead - 1);
  const shown = Math.min(waiting, 6);
  return (
    <div className="flex items-center gap-1.5" aria-hidden>
      <IconTile icon={Stethoscope} t="teal" size="sm" soft />
      {q.ahead > 0 && (
        <span className="h-3.5 w-3.5 animate-pulse rounded-full bg-ios-teal ring-4 ring-ios-teal-soft" />
      )}
      {Array.from({ length: shown }, (_, i) => (
        <span key={i} className="h-3 w-3 rounded-full bg-ios-orange/80" />
      ))}
      {waiting > shown && (
        <span className="text-[13px] font-semibold text-ios-orange">+{waiting - shown}</span>
      )}
      <span
        className={cn(
          "ml-1 grid h-8 min-w-8 place-items-center rounded-full px-2 text-[14px] font-bold tabular-nums text-white",
          q.ahead === 0 ? "bg-ios-green" : "bg-ios-label",
        )}
      >
        {q.token}
      </span>
    </div>
  );
}

function TokenCard({ q }: { q: Queue }) {
  const t = useT();
  return (
    <Card className="space-y-4">
      <div className="flex items-center gap-2.5">
        <IconTile icon={Ticket} t="orange" size="sm" />
        <span className="text-[15px] font-semibold text-ios-label">{t("today_is_visit")}</span>
      </div>
      <div className="flex items-end justify-between gap-3">
        <div>
          <p className="text-[13px] text-ios-secondary">{t("your_token")}</p>
          <p className="text-[64px] font-bold tabular-nums leading-none tracking-tight text-ios-label">
            {q.token}
          </p>
        </div>
        <div className="pb-1 text-right">
          <p
            className={cn(
              "text-[17px] font-semibold",
              q.ahead === 0 ? "text-ios-green" : "text-ios-orange",
            )}
          >
            {q.ahead === 0 ? t("your_turn") : t("ahead", { n: q.ahead })}
          </p>
          <p className="text-[13px] text-ios-secondary">{t("now_serving", { n: q.now_serving })}</p>
        </div>
      </div>
      <QueueStrip q={q} />
      <div className="flex items-center gap-2 rounded-2xl bg-ios-bg px-3 py-2.5">
        <House className="h-6 w-6 text-ios-label" strokeWidth={2} aria-hidden />
        <span className="h-0 w-6 border-t-2 border-dashed border-ios-tertiary" aria-hidden />
        <Hospital className="h-6 w-6 text-ios-teal" strokeWidth={2} aria-hidden />
        <div className="ml-auto text-right">
          <p className="text-[11px] text-ios-secondary">{t("leave_home_by")}</p>
          <p className="text-[22px] font-semibold tabular-nums leading-tight text-ios-label">
            {q.leave_by}
          </p>
        </div>
      </div>
    </Card>
  );
}

function AppointmentRow({ a, lang, onOpen }: { a: Appointment; lang: Lang; onOpen: () => void }) {
  const dayLabel = useDayLabel();
  return (
    <button
      type="button"
      onClick={onOpen}
      className="flex w-full items-center gap-4 rounded-[22px] bg-white p-4 text-left transition-colors active:bg-ios-fill"
    >
      <DateTile iso={a.start} lang={lang} />
      <div className="min-w-0 flex-1">
        <p className="text-[13px] font-semibold text-ios-teal">{dayLabel(a.start)}</p>
        <p className="text-[22px] font-semibold tabular-nums leading-tight text-ios-label">
          {time(a.start, lang)}
        </p>
        <p className="truncate text-[15px] text-ios-label">{a.doctor}</p>
        <p className="truncate text-[13px] text-ios-secondary">{a.department}</p>
      </div>
      <ChevronRight className="h-5 w-5 shrink-0 text-ios-tertiary" aria-hidden />
    </button>
  );
}

function NoVisit() {
  const t = useT();
  return (
    <Card className="flex items-center gap-3">
      <IconTile icon={CalendarX2} t="grey" />
      <p className="text-[15px] text-ios-secondary">{t("no_appointment")}</p>
    </Card>
  );
}

function PausedCard() {
  const t = useT();
  return (
    <Card className="flex items-start gap-3 bg-ios-orange-soft">
      <IconTile icon={HeartHandshake} t="orange" />
      <div>
        <p className="text-[17px] font-semibold leading-snug text-ios-label">{t("paused_title")}</p>
        <p className="mt-0.5 text-[15px] leading-snug text-ios-label/75">{t("paused_body")}</p>
      </div>
    </Card>
  );
}

// ------------------------------------------------------------------ screens

function HomeScreen({
  home,
  lang,
  go,
  onReschedule,
  onCall,
}: {
  home: PatientHome;
  lang: Lang;
  go: (t: Tab) => void;
  onReschedule: () => void;
  onCall: () => void;
}) {
  const t = useT();
  const locked = Boolean(home.appointment && !home.can_reschedule);
  return (
    <div className="space-y-4 px-4 pb-6">
      <div className="flex items-start justify-between gap-2">
        <LargeTitle kicker={longDate(new Date(), lang)}>
          {t("greeting", { name: home.patient.first_name })}
        </LargeTitle>
        <LangSwitch className="mt-5 shrink-0 border-ios-separator" />
      </div>
      {home.paused && <PausedCard />}
      {home.queue && <TokenCard q={home.queue} />}
      {home.appointment ? (
        <AppointmentRow a={home.appointment} lang={lang} onOpen={() => go("visit")} />
      ) : (
        <NoVisit />
      )}
      <div className="grid grid-cols-2 gap-3">
        <ActionTile
          icon={CalendarClock}
          t="blue"
          label={t("reschedule")}
          disabled={!home.can_reschedule}
          badge={locked ? Lock : undefined}
          onClick={home.can_reschedule ? onReschedule : () => go("visit")}
        />
        <ActionTile
          icon={Pill}
          t="indigo"
          label={t("my_medicines")}
          onClick={() => go("medicines")}
        />
        <ActionTile icon={PhoneIncoming} t="green" label={t("call_me_back")} onClick={onCall} />
        <ActionTile icon={Phone} t="teal" label={t("call_hospital")} href="/call" />
      </div>
    </div>
  );
}

function VisitScreen({
  home,
  lang,
  onReschedule,
}: {
  home: PatientHome;
  lang: Lang;
  onReschedule: () => void;
}) {
  const t = useT();
  const dayLabel = useDayLabel();
  const a = home.appointment;
  const rows: { icon: LucideIcon; text: string | null }[] = a
    ? [
        { icon: Stethoscope, text: a.doctor },
        { icon: Hospital, text: a.department },
        { icon: ClipboardList, text: a.reason || null },
      ]
    : [];
  return (
    <div className="space-y-4 px-4 pb-6">
      <LargeTitle>{t("appointment")}</LargeTitle>
      {!a ? (
        <NoVisit />
      ) : (
        <>
          {home.paused && <PausedCard />}
          <Card className="space-y-4">
            <div className="flex items-center gap-4">
              <DateTile iso={a.start} lang={lang} size="lg" />
              <div>
                <p className="text-[15px] font-semibold text-ios-teal">{dayLabel(a.start)}</p>
                <p className="text-[34px] font-bold tabular-nums leading-tight text-ios-label">
                  {time(a.start, lang)}
                </p>
              </div>
            </div>
            <ul className="divide-y divide-ios-separator">
              {rows
                .filter((r) => r.text)
                .map(({ icon, text }) => (
                  <li key={text} className="flex items-center gap-3 py-2.5">
                    <IconTile icon={icon} t="teal" size="sm" soft />
                    <span className="text-[16px] text-ios-label">{text}</span>
                  </li>
                ))}
            </ul>
          </Card>
          {home.queue && <TokenCard q={home.queue} />}
          {home.can_reschedule ? (
            <BigButton icon={CalendarClock} t="blue" onClick={onReschedule}>
              {t("reschedule")}
            </BigButton>
          ) : (
            <div className="space-y-2">
              <BigButton icon={Lock} t="grey" variant="soft" disabled>
                {t("reschedule")}
              </BigButton>
              <p className="px-2 text-center text-[13px] text-ios-secondary">
                {home.paused ? t("paused_body") : t("err_not_now")}
              </p>
            </div>
          )}
        </>
      )}
    </div>
  );
}

const TOD: Record<TimeOfDay, { icon: LucideIcon; on: string; glyph: string }> = {
  morning: { icon: Sunrise, on: "bg-ios-orange-soft", glyph: "text-ios-orange" },
  afternoon: { icon: Sun, on: "bg-[#FFF8D6]", glyph: "text-[#D99A00]" },
  evening: { icon: Sunset, on: "bg-[#FDEBF3]", glyph: "text-[#E0457B]" },
  night: { icon: Moon, on: "bg-ios-indigo-soft", glyph: "text-ios-indigo" },
};

function MedicinesScreen({ home }: { home: PatientHome }) {
  const t = useT();
  return (
    <div className="space-y-4 px-4 pb-6">
      <LargeTitle>{t("my_medicines")}</LargeTitle>
      {home.medicines.length === 0 && (
        <Card className="flex items-center gap-3">
          <IconTile icon={Pill} t="grey" />
          <p className="text-[15px] text-ios-secondary">{t("no_medicines")}</p>
        </Card>
      )}
      {home.medicines.map((m) => {
        const when = new Set(m.times.map(timeOfDay));
        return (
          <Card key={m.name} className="space-y-3">
            <div className="flex items-center gap-3">
              <IconTile icon={Pill} t="indigo" />
              <div className="min-w-0">
                <p className="text-[17px] font-semibold text-ios-label">{m.name}</p>
                <p className="text-[13px] text-ios-secondary">{m.instructions}</p>
              </div>
            </div>
            <div className="grid grid-cols-4 gap-2">
              {TIMES_OF_DAY.map((tod) => {
                const on = when.has(tod);
                const { icon: Icon, ...c } = TOD[tod];
                return (
                  <div
                    key={tod}
                    aria-label={on ? t(tod) : undefined}
                    className={cn(
                      "flex flex-col items-center gap-1 rounded-xl py-2.5",
                      on ? c.on : "bg-ios-fill",
                    )}
                  >
                    <Icon
                      className={cn("h-6 w-6", on ? c.glyph : "text-ios-tertiary/70")}
                      strokeWidth={2.2}
                    />
                    <span
                      className={cn(
                        "text-[11px] font-medium",
                        on ? "text-ios-label" : "text-ios-tertiary",
                      )}
                    >
                      {t(tod)}
                    </span>
                    {on && <Check className="h-3.5 w-3.5 text-ios-label" strokeWidth={3} />}
                  </div>
                );
              })}
            </div>
          </Card>
        );
      })}
    </div>
  );
}

function HelpScreen({ within, onCall }: { within: number | null; onCall: () => void }) {
  const t = useT();
  return (
    <div className="space-y-4 px-4 pb-6">
      <LargeTitle>{t("tab_help")}</LargeTitle>
      <Card className="flex flex-col items-center gap-2 py-7 text-center">
        {within != null ? (
          <>
            <IconTile icon={Check} t="green" size="xl" />
            <p className="mt-2 text-[22px] font-semibold text-ios-label">{t("call_requested")}</p>
            <p className="flex items-center gap-1.5 text-[17px] text-ios-secondary">
              <Clock className="h-5 w-5" /> {t("within_minutes", { n: within })}
            </p>
          </>
        ) : (
          <>
            <button
              type="button"
              onClick={onCall}
              aria-label={t("call_me_back")}
              className="grid h-24 w-24 place-items-center rounded-full bg-ios-green text-white shadow-[0_12px_30px_-8px_rgba(52,199,89,0.65)] transition-transform active:scale-95"
            >
              <PhoneIncoming className="h-11 w-11" strokeWidth={2.2} />
            </button>
            <p className="mt-2 text-[22px] font-semibold text-ios-label">{t("call_me_back")}</p>
            <p className="text-[15px] text-ios-secondary">{t("call_me_back_hint")}</p>
          </>
        )}
      </Card>
      <Link
        href="/call"
        className="flex items-center gap-4 rounded-[22px] bg-white p-4 transition-colors active:bg-ios-fill"
      >
        <IconTile icon={Phone} t="teal" />
        <div className="min-w-0 flex-1">
          <p className="text-[17px] font-semibold text-ios-label">{t("call_hospital")}</p>
          <p className="text-[13px] text-ios-secondary">{t("call_hospital_hint")}</p>
        </div>
        <ChevronRight className="h-5 w-5 text-ios-tertiary" aria-hidden />
      </Link>
      <Card className="flex items-center gap-4">
        <IconTile icon={Languages} t="blue" />
        <span className="flex-1 text-[17px] font-semibold text-ios-label">{t("language")}</span>
        <LangSwitch className="border-ios-separator" />
      </Card>
    </div>
  );
}

// ------------------------------------------------------------------ the app

/**
 * The patient app (J5.1): four tabs (home, visit, medicines, help) and one pushed screen
 * (reschedule) with a back chevron. Data from /api/patient/{id}/home, refreshed every 15 s.
 */
export function PatientApp({ patientId }: { patientId: string }) {
  const t = useT();
  const { lang } = useContext(LangContext);
  const [home, setHome] = useState<PatientHome | null>(null);
  const [offline, setOffline] = useState(false);
  const [tab, setTab] = useState<Tab>("home");
  const [rescheduling, setRescheduling] = useState(false);
  const [sheet, setSheet] = useState(false);
  const [calling, setCalling] = useState(false);
  const [within, setWithin] = useState<number | null>(null);
  const scroller = useRef<HTMLDivElement>(null);

  const load = useCallback(
    () =>
      api
        .patientHome(patientId)
        .then((h) => {
          setHome(h);
          setOffline(false);
        })
        .catch(() => setOffline(true)),
    [patientId],
  );
  useEffect(() => {
    setHome(null);
    setTab("home");
    setRescheduling(false);
    setWithin(null);
    load();
    const id = setInterval(load, POLL_MS);
    return () => clearInterval(id);
  }, [load]);

  useEffect(() => {
    scroller.current?.scrollTo({ top: 0 });
  }, [tab, rescheduling]);

  const go = (next: Tab) => {
    setRescheduling(false);
    setTab(next);
  };
  const requestCall = async () => {
    setCalling(true);
    try {
      const r = await api.callStaff(patientId, lang);
      setWithin(r.within_minutes);
    } catch {
      setOffline(true);
      setSheet(false);
    } finally {
      setCalling(false);
    }
  };
  const closeSheet = () => setSheet(false);

  let screen: React.ReactNode;
  if (!home) {
    screen = offline ? (
      <div className="grid h-full min-h-[420px] place-items-center px-8 text-center">
        <div className="flex flex-col items-center gap-3">
          <IconTile icon={CloudOff} t="red" size="xl" />
          <p className="text-[17px] text-ios-label">{t("offline")}</p>
          <BigButton variant="soft" onClick={load}>
            {t("try_again")}
          </BigButton>
        </div>
      </div>
    ) : (
      <div className="space-y-4 px-4 pt-14" aria-busy>
        {[120, 180, 124].map((h) => (
          <div key={h} className="animate-pulse rounded-[22px] bg-white/70" style={{ height: h }} />
        ))}
      </div>
    );
  } else if (rescheduling && home.appointment) {
    screen = (
      <Reschedule
        patientId={patientId}
        appt={home.appointment}
        lang={lang}
        onBack={() => setRescheduling(false)}
        onDone={() => {
          load();
          go("home");
        }}
      />
    );
  } else if (tab === "visit") {
    screen = <VisitScreen home={home} lang={lang} onReschedule={() => setRescheduling(true)} />;
  } else if (tab === "medicines") {
    screen = <MedicinesScreen home={home} />;
  } else if (tab === "help") {
    screen = <HelpScreen within={within} onCall={() => setSheet(true)} />;
  } else {
    screen = (
      <HomeScreen
        home={home}
        lang={lang}
        go={go}
        onReschedule={() => setRescheduling(true)}
        onCall={() => setSheet(true)}
      />
    );
  }

  return (
    <>
      <div ref={scroller} className="flex-1 sm:overflow-y-auto">
        {screen}
      </div>
      {!rescheduling && <TabBar tab={tab} onChange={go} />}
      <Sheet open={sheet} onClose={closeSheet}>
        <div className="flex flex-col items-center gap-2 text-center">
          <IconTile icon={within != null ? Check : PhoneIncoming} t="green" size="xl" />
          {within != null ? (
            <>
              <p className="mt-2 text-[22px] font-semibold text-ios-label">{t("call_requested")}</p>
              <p className="flex items-center gap-1.5 text-[17px] text-ios-secondary">
                <Clock className="h-5 w-5" /> {t("within_minutes", { n: within })}
              </p>
              <div className="mt-5 w-full">
                <BigButton icon={Check} onClick={closeSheet}>
                  {t("done")}
                </BigButton>
              </div>
            </>
          ) : (
            <>
              <p className="mt-2 text-[22px] font-semibold text-ios-label">
                {t("call_me_back_ask")}
              </p>
              <p className="text-[15px] text-ios-secondary">{t("call_me_back_hint")}</p>
              <div className="mt-5 grid w-full grid-cols-2 gap-3">
                <BigButton icon={X} t="grey" variant="soft" onClick={closeSheet}>
                  {t("cancel")}
                </BigButton>
                <BigButton icon={Check} t="green" onClick={requestCall} busy={calling}>
                  {t("confirm")}
                </BigButton>
              </div>
            </>
          )}
        </div>
      </Sheet>
    </>
  );
}
