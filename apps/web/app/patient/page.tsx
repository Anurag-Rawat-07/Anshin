"use client";

import Link from "next/link";
import { useContext, useEffect, useState } from "react";
import { ArrowUpRight } from "lucide-react";
import { OfflineNotice } from "@/components/patient/OfflineNotice";
import { PatientApp } from "@/components/patient/PatientApp";
import { useOnline } from "@/components/patient/Pwa";
import { HIDE_INSTALLED } from "@/components/patient/pwaShared";
import { PhoneFrame } from "@/components/patient/ui";
import { LangContext } from "@/lib/i18n";
import type { Lang } from "@/lib/types";
import { cn } from "@/lib/utils";

/** Seeded demo patients. Picking one stands for the app login (demo: no OTP). */
const PATIENT_KEY = "anshin.patient"; // the installed app opens as the last patient picked

const PERSONAS: {
  id: string;
  name: string;
  lang: Lang;
  script: string;
  note: string;
  hue: string;
}[] = [
  {
    id: "pat_lakshmi",
    name: "Lakshmi",
    lang: "kn",
    script: "ಕ",
    note: "With the nurse",
    hue: "bg-ios-orange",
  },
  {
    id: "pat_farhan",
    name: "Farhan",
    lang: "hi",
    script: "ह",
    note: "Can change his visit",
    hue: "bg-ios-blue",
  },
  {
    id: "pat_mohan",
    name: "Mohan",
    lang: "kn",
    script: "ಕ",
    note: "On medicines",
    hue: "bg-ios-indigo",
  },
  {
    id: "pat_asha",
    name: "Asha",
    lang: "en",
    script: "EN",
    note: "Nothing booked",
    hue: "bg-ios-teal",
  },
];

const TRY: { text: string; href?: string; link?: string }[] = [
  {
    text: "Open Farhan, tap Change time and pick a new slot. The confirmation turns up in his WhatsApp.",
    href: "/whatsapp",
    link: "WhatsApp",
  },
  {
    text: "In Dev, switch on “WhatsApp messages are not delivered”, then change it again. The same update arrives by SMS.",
    href: "/dev",
    link: "Dev",
  },
  {
    text: "Switch on “booking fails” and try twice. Nothing is confirmed; the front desk gets a callback to make instead.",
  },
  {
    text: "Tap Call me back. The request shows on the front desk straight away.",
    href: "/dashboard",
    link: "Front desk",
  },
  {
    text: "Lakshmi's changes are on hold while the nurse handles her chest-pain call. Only staff can lift that.",
    href: "/dashboard/nurse",
    link: "Nurse queue",
  },
];

function TryIt({ className }: { className?: string }) {
  return (
    <section className={cn("rounded-xl border border-border bg-card", className)}>
      <div className="border-b border-border px-4 py-3">
        <h2 className="text-[15px] font-semibold">Things to try</h2>
        <p className="mt-0.5 text-xs text-muted-foreground">No API key needed for any of these.</p>
      </div>
      <ol className="space-y-3 px-4 py-4 text-sm text-muted-foreground">
        {TRY.map((s, i) => (
          <li key={i} className="flex gap-3">
            <span className="mt-0.5 grid h-5 w-5 shrink-0 place-items-center rounded-full bg-muted text-[11px] font-semibold text-foreground">
              {i + 1}
            </span>
            <span>
              {s.text}{" "}
              {s.href && (
                <Link
                  href={s.href}
                  className="inline-flex items-center font-medium text-primary hover:underline"
                >
                  {s.link}
                  <ArrowUpRight className="h-3.5 w-3.5" />
                </Link>
              )}
            </span>
          </li>
        ))}
      </ol>
    </section>
  );
}

/** Patient mobile view (J5.1): the app in a phone, plus demo controls beside it. */
export default function PatientPage() {
  const { setLang } = useContext(LangContext);
  const [pid, setPid] = useState(PERSONAS[0].id);
  const online = useOnline();

  useEffect(() => {
    // Deep link for the demo: /patient?p=pat_farhan. Else the last patient picked, so the
    // installed app (which always starts at /patient) opens as that patient.
    let p = new URLSearchParams(window.location.search).get("p");
    try {
      p ??= localStorage.getItem(PATIENT_KEY);
    } catch {
      /* storage blocked: the first patient */
    }
    if (p && PERSONAS.some((x) => x.id === p)) setPid(p);
  }, []);

  const choose = (p: (typeof PERSONAS)[number]) => {
    setPid(p.id);
    setLang(p.lang);
    try {
      localStorage.setItem(PATIENT_KEY, p.id);
    } catch {
      /* ignore */
    }
    window.history.replaceState(null, "", `?p=${p.id}`);
  };

  return (
    // Same layout as Call and WhatsApp: who is signed in | the phone | things to try.
    // Installed (standalone), only the phone screen shows: no sign-in list, no demo notes.
    <main className="mx-auto max-w-7xl px-4 py-6 [@media(display-mode:standalone)]:py-0 [[data-standalone]_&]:py-0">
      <div className="grid items-start gap-6 lg:grid-cols-[minmax(0,1fr)_393px] lg:gap-10 xl:grid-cols-[320px_393px_minmax(0,1fr)]">
        <aside className={cn("min-w-0 space-y-5", HIDE_INSTALLED)}>
          <div>
            <h1 className="text-2xl font-semibold tracking-tight">Patient app</h1>
            <p className="mt-1 text-sm text-muted-foreground">
              What a patient sees on their phone: today&apos;s token, the next visit, medicines and
              a way to reach us. Every tap goes through the same checks as a call.
            </p>
          </div>
          <div className="space-y-3 rounded-xl border border-border bg-card p-4">
            <div>
              <p className="mb-1.5 text-xs font-medium text-muted-foreground">Signed in as</p>
              <div className="grid gap-1">
                {PERSONAS.map((p) => (
                  <button
                    key={p.id}
                    type="button"
                    onClick={() => choose(p)}
                    aria-pressed={pid === p.id}
                    className={cn(
                      "flex items-center gap-3 rounded-lg px-3 py-2 text-left text-sm transition-colors",
                      pid === p.id ? "bg-accent" : "hover:bg-muted",
                    )}
                  >
                    <span
                      className={cn(
                        "grid h-8 w-8 shrink-0 place-items-center rounded-full text-[13px] font-semibold text-white",
                        p.hue,
                      )}
                    >
                      {p.name[0]}
                    </span>
                    <span className="min-w-0">
                      <span className="font-medium">{p.name}</span>{" "}
                      <span className="text-muted-foreground">· {p.note}</span>
                    </span>
                    <span className="ml-auto text-xs text-muted-foreground">{p.script}</span>
                  </button>
                ))}
              </div>
            </div>
            <p className="border-t border-border pt-3 text-xs text-muted-foreground">
              Picking a patient stands in for signing in. There is no OTP in the demo.
            </p>
          </div>
        </aside>

        <div className="flex flex-col items-center lg:row-span-2 xl:row-span-1">
          <PhoneFrame>{online ? <PatientApp patientId={pid} /> : <OfflineNotice />}</PhoneFrame>
        </div>

        <TryIt className={cn("min-w-0", HIDE_INSTALLED)} />
      </div>
    </main>
  );
}
