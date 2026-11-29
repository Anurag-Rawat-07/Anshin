"use client";

import Link from "next/link";
import { useContext, useEffect, useState } from "react";
import { ArrowUpRight } from "lucide-react";
import { PatientApp } from "@/components/patient/PatientApp";
import { PhoneFrame } from "@/components/patient/ui";
import { LangContext } from "@/lib/i18n";
import type { Lang } from "@/lib/types";
import { cn } from "@/lib/utils";

/** Seeded demo patients. Picking one stands for the app login (demo: no OTP). */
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
    note: "Visit day · nurse case",
    hue: "bg-ios-orange",
  },
  {
    id: "pat_farhan",
    name: "Farhan",
    lang: "hi",
    script: "ह",
    note: "Can reschedule",
    hue: "bg-ios-blue",
  },
  {
    id: "pat_mohan",
    name: "Mohan",
    lang: "kn",
    script: "ಕ",
    note: "Medicines",
    hue: "bg-ios-indigo",
  },
  {
    id: "pat_asha",
    name: "Asha",
    lang: "en",
    script: "EN",
    note: "No visit booked",
    hue: "bg-ios-teal",
  },
];

const TRY: { text: string; href?: string; link?: string }[] = [
  {
    text: "Farhan → Reschedule → pick a time. The confirmation lands in WhatsApp.",
    href: "/whatsapp",
    link: "WhatsApp",
  },
  {
    text: "Turn on “WhatsApp messages are not delivered” in Dev and reschedule again: the same update arrives by SMS.",
    href: "/dev",
    link: "Dev",
  },
  {
    text: "Turn on “FHIR booking fails every time” and reschedule twice: no confirmation, a callback ticket instead.",
  },
  {
    text: "Call me back: the ticket shows on the dashboard at once.",
    href: "/dashboard",
    link: "Dashboard",
  },
  {
    text: "Lakshmi: changes are paused while the nurse handles her chest-pain call. Only staff can resume.",
  },
];

function TryIt({ className }: { className?: string }) {
  return (
    <section className={cn("rounded-2xl border border-border bg-card p-4", className)}>
      <h2 className="text-sm font-semibold">Try it (no API key needed)</h2>
      <ol className="mt-2 space-y-2 text-sm text-muted-foreground">
        {TRY.map((s, i) => (
          <li key={i} className="flex gap-2">
            <span className="mt-0.5 grid h-5 w-5 shrink-0 place-items-center rounded-full bg-muted text-[11px] font-semibold text-foreground">
              {i + 1}
            </span>
            <span>
              {s.text}{" "}
              {s.href && (
                <Link href={s.href} className="inline-flex items-center font-medium text-primary">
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

  useEffect(() => {
    // Deep link for the demo: /patient?p=pat_farhan
    const p = new URLSearchParams(window.location.search).get("p");
    if (p && PERSONAS.some((x) => x.id === p)) setPid(p);
  }, []);

  const choose = (p: (typeof PERSONAS)[number]) => {
    setPid(p.id);
    setLang(p.lang);
    window.history.replaceState(null, "", `?p=${p.id}`);
  };

  return (
    <main className="mx-auto flex max-w-6xl flex-col items-center gap-5 px-4 py-4 sm:py-8 lg:flex-row lg:items-start lg:justify-center lg:gap-12">
      <aside className="w-full max-w-[393px] space-y-4 lg:w-[300px] lg:pt-4">
        <div>
          <p className="text-xs font-medium uppercase tracking-wide text-muted-foreground">
            Demo · open the app as
          </p>
          <div className="mt-2 grid grid-cols-4 gap-2 lg:grid-cols-1">
            {PERSONAS.map((p) => (
              <button
                key={p.id}
                type="button"
                onClick={() => choose(p)}
                aria-pressed={pid === p.id}
                className={cn(
                  "flex flex-col items-center gap-1 rounded-xl border p-2 text-center transition-colors lg:flex-row lg:gap-3 lg:text-left",
                  pid === p.id
                    ? "border-primary bg-accent"
                    : "border-border bg-card hover:bg-muted",
                )}
              >
                <span
                  className={cn(
                    "grid h-9 w-9 shrink-0 place-items-center rounded-full text-sm font-semibold text-white",
                    p.hue,
                  )}
                >
                  {p.name[0]}
                </span>
                <span className="min-w-0">
                  <span className="block text-sm font-medium">
                    {p.name} <span className="text-muted-foreground">{p.script}</span>
                  </span>
                  <span className="hidden text-xs text-muted-foreground lg:block">{p.note}</span>
                </span>
              </button>
            ))}
          </div>
          <p className="mt-2 text-xs text-muted-foreground">
            No login in the demo: picking a patient stands for signing in. Every tap still goes
            through the engine&apos;s guards.
          </p>
        </div>
        <TryIt className="hidden lg:block" />
      </aside>

      <PhoneFrame>
        <PatientApp patientId={pid} />
      </PhoneFrame>

      <TryIt className="hidden w-full max-w-[393px] sm:block lg:hidden" />
    </main>
  );
}
