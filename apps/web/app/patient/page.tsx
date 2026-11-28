"use client";

import { useContext, useEffect, useState } from "react";
import { CalendarClock, Phone, Pill, RefreshCw, Ticket } from "lucide-react";
import { LangSwitch } from "@/components/LangSwitch";
import { api } from "@/lib/api";
import { LangContext, useT } from "@/lib/i18n";
import type { PatientHome } from "@/lib/types";

const DEMO_PATIENTS = [
  { id: "pat_lakshmi", label: "Lakshmi (kn)" },
  { id: "pat_farhan", label: "Farhan (hi)" },
  { id: "pat_asha", label: "Asha (en)" },
];

/** Phone-width patient view. TODO(jiten): OTP login instead of the demo picker. */
export default function PatientPage() {
  const t = useT();
  const { lang } = useContext(LangContext);
  const [pid, setPid] = useState(DEMO_PATIENTS[0].id);
  const [home, setHome] = useState<PatientHome | null>(null);
  const [note, setNote] = useState<string | null>(null);

  useEffect(() => {
    setHome(null);
    setNote(null);
    api
      .patientHome(pid)
      .then(setHome)
      .catch(() => {});
  }, [pid]);

  const callStaff = async () => {
    const r = await api.callStaff(pid);
    setNote(t("callback_created", { n: r.within_minutes }));
  };

  const fmt = (iso: string) =>
    new Date(iso).toLocaleString(lang === "en" ? "en-IN" : `${lang}-IN`, {
      weekday: "short",
      day: "numeric",
      month: "short",
      hour: "2-digit",
      minute: "2-digit",
      timeZone: "Asia/Kolkata",
    });

  return (
    <div className="flex min-h-screen flex-col items-center gap-3 bg-muted px-4 py-6">
      <div className="flex items-center gap-2 text-xs text-muted-foreground">
        Demo patient:
        <select
          value={pid}
          onChange={(e) => setPid(e.target.value)}
          className="rounded border border-border bg-card px-2 py-1"
        >
          {DEMO_PATIENTS.map((p) => (
            <option key={p.id} value={p.id}>
              {p.label}
            </option>
          ))}
        </select>
      </div>

      <div className="w-full max-w-[390px] overflow-hidden rounded-[2rem] border-8 border-foreground/90 bg-background shadow-xl">
        <div className="flex items-center justify-between bg-primary px-5 py-4 text-primary-foreground">
          <div>
            <p className="text-xs opacity-80">{t("app_title")}</p>
            <p className="text-lg font-semibold">
              {home ? t("greeting", { name: home.patient.first_name }) : "…"}
            </p>
          </div>
          <LangSwitch className="border-white/30 bg-white/10 [&_button]:text-white/80" />
        </div>

        <div className="space-y-3 p-4">
          {home?.queue && (
            <section className="rounded-xl bg-card p-4 shadow-sm">
              <p className="flex items-center gap-1.5 text-xs text-muted-foreground">
                <Ticket className="h-3.5 w-3.5" /> {t("your_token")}
              </p>
              <p className="text-5xl font-bold tabular-nums text-primary">{home.queue.token}</p>
              <p className="mt-1 text-sm font-medium">
                {t("now_serving", { n: home.queue.now_serving })} ·{" "}
                {t("ahead", { n: home.queue.ahead })} · {t("leave_by", { t: home.queue.leave_by })}
              </p>
            </section>
          )}

          <section className="rounded-xl bg-card p-4 shadow-sm">
            <p className="mb-1 flex items-center gap-1.5 text-xs text-muted-foreground">
              <CalendarClock className="h-3.5 w-3.5" /> {t("appointment")}
            </p>
            {home?.appointment ? (
              <>
                <p className="font-semibold">{fmt(home.appointment.start)}</p>
                <p className="text-sm text-muted-foreground">
                  {home.appointment.doctor} · {home.appointment.department}
                </p>
              </>
            ) : (
              <p className="text-sm text-muted-foreground">{t("no_appointment")}</p>
            )}
          </section>

          <section className="rounded-xl bg-card p-4 shadow-sm">
            <p className="mb-2 flex items-center gap-1.5 text-xs text-muted-foreground">
              <Pill className="h-3.5 w-3.5" /> {t("my_medicines")}
            </p>
            <ul className="space-y-1.5 text-sm">
              {(home?.medicines ?? []).map((m) => (
                <li key={m.name} className="flex justify-between">
                  <span className="font-medium">{m.name}</span>
                  <span className="text-xs text-muted-foreground">{m.times.join(" · ")}</span>
                </li>
              ))}
              {home && home.medicines.length === 0 && <li className="text-muted-foreground">—</li>}
            </ul>
          </section>

          <div className="grid grid-cols-2 gap-2">
            <button
              disabled
              title={t("coming_soon")}
              className="flex flex-col items-center gap-1 rounded-xl bg-card p-3 text-sm shadow-sm disabled:opacity-60"
            >
              <RefreshCw className="h-5 w-5 text-primary" /> {t("reschedule")}
            </button>
            <button
              onClick={callStaff}
              className="flex flex-col items-center gap-1 rounded-xl bg-card p-3 text-sm shadow-sm hover:bg-accent"
            >
              <Phone className="h-5 w-5 text-primary" /> {t("call_staff")}
            </button>
          </div>
          {note && <p className="rounded-lg bg-accent p-3 text-sm">{note}</p>}
        </div>
      </div>
    </div>
  );
}
