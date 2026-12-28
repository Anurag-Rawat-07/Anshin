"use client";

import Link from "next/link";
import { usePathname } from "next/navigation";
import { useEffect, useState } from "react";
import { Building2, MessageCircle, Phone, Smartphone, UserRound } from "lucide-react";
import { api } from "@/lib/api";
import { cn } from "@/lib/utils";
import { SystemPill } from "./KeyNotSetBanner";
import { Logo } from "./Logo";

/**
 * Two views of one product: the hospital's staff (front desk, nurse queue) and its
 * patients (a phone call, WhatsApp, the app). The switch on the right changes view; the
 * navigation only ever shows the current view's pages.
 */
const STAFF = [
  { href: "/dashboard", label: "Front desk" },
  { href: "/dashboard/nurse", label: "Nurse queue" },
  { href: "/setup", label: "Clinic setup" },
];
const PATIENT = [
  { href: "/call", label: "Call", icon: Phone },
  { href: "/whatsapp", label: "WhatsApp", icon: MessageCircle },
  { href: "/patient", label: "App", icon: Smartphone },
];
const LAST_KEY = "anshin.lastView";

function isActive(path: string, href: string) {
  if (href === "/dashboard") return path === "/dashboard" || path.startsWith("/dashboard/calls");
  return path.startsWith(href);
}

/** Open nurse cases, for the count next to "Nurse queue". */
function useOpenCases() {
  const [n, setN] = useState<number | null>(null);
  useEffect(() => {
    const load = () =>
      api
        .stats()
        .then((s) => setN(s.open_escalations))
        .catch(() => {});
    load();
    const t = setInterval(load, 15000);
    return () => clearInterval(t);
  }, []);
  return n;
}

/** The last page seen in each view, so switching back returns to it. */
function useLastPages(path: string, patient: boolean) {
  const [last, setLast] = useState({ staff: "/dashboard", patient: "/call" });
  useEffect(() => {
    try {
      const saved = JSON.parse(sessionStorage.getItem(LAST_KEY) ?? "{}");
      setLast((l) => ({ ...l, ...saved }));
    } catch {
      /* storage may be unavailable: defaults are fine */
    }
  }, []);
  useEffect(() => {
    setLast((l) => {
      const next = { ...l, [patient ? "patient" : "staff"]: path };
      try {
        sessionStorage.setItem(LAST_KEY, JSON.stringify(next));
      } catch {
        /* ignore */
      }
      return next;
    });
  }, [path, patient]);
  return last;
}

export function AppHeader() {
  const path = usePathname();
  const patient = PATIENT.some((n) => path.startsWith(n.href));
  const open = useOpenCases();
  const last = useLastPages(path, patient);

  const link = (active: boolean) =>
    cn(
      "inline-flex shrink-0 items-center gap-1.5 whitespace-nowrap rounded-lg px-2.5 py-1.5 text-sm transition-colors",
      active
        ? patient
          ? "bg-card font-medium text-foreground shadow-sm"
          : "bg-muted font-medium text-foreground"
        : "text-muted-foreground hover:text-foreground",
    );
  const view = (on: boolean) =>
    cn(
      "inline-flex items-center gap-1.5 rounded-md px-2.5 py-1 text-[13px] font-medium transition-colors sm:px-3",
      on ? "bg-card text-foreground shadow-sm" : "text-muted-foreground hover:text-foreground",
    );

  return (
    <header
      className={cn(
        "sticky top-0 z-20 border-b border-border backdrop-blur",
        patient ? "bg-accent/90" : "bg-card/95",
      )}
    >
      <div className="mx-auto flex max-w-7xl flex-wrap items-center gap-x-5 gap-y-2 px-4 py-2.5">
        <Link href={patient ? "/call" : "/dashboard"} aria-label="Anshin home">
          <Logo />
        </Link>

        <nav className="order-3 -mx-1 flex w-full items-center gap-1 overflow-x-auto md:order-2 md:mx-0 md:w-auto">
          {patient
            ? PATIENT.map(({ href, label, icon: Icon }) => (
                <Link key={href} href={href} className={link(isActive(path, href))}>
                  <Icon className="h-3.5 w-3.5" />
                  {label}
                </Link>
              ))
            : STAFF.map((n) => (
                <Link key={n.href} href={n.href} className={link(isActive(path, n.href))}>
                  {n.label}
                  {n.href === "/dashboard/nurse" && !!open && (
                    <span className="grid h-5 min-w-5 place-items-center rounded-full bg-destructive px-1.5 text-[11px] font-semibold tabular-nums text-white">
                      {open}
                    </span>
                  )}
                </Link>
              ))}
        </nav>

        <div className="order-2 ml-auto flex items-center gap-2 md:order-3">
          <SystemPill />
          {!patient && (
            <Link href="/dev" className={cn(link(isActive(path, "/dev")), "hidden sm:inline-flex")}>
              Dev
            </Link>
          )}
          <div
            role="group"
            aria-label="Switch view"
            className="inline-flex rounded-lg border border-border bg-muted p-0.5"
          >
            <Link
              href={last.staff}
              aria-current={!patient ? "page" : undefined}
              className={view(!patient)}
              title="The hospital's screens: front desk and nurse queue"
            >
              <Building2 className="h-3.5 w-3.5" /> Staff
            </Link>
            <Link
              href={last.patient}
              aria-current={patient ? "page" : undefined}
              className={view(patient)}
              title="What patients see: a phone call, WhatsApp and the app"
            >
              <UserRound className="h-3.5 w-3.5" /> Patient
            </Link>
          </div>
        </div>
      </div>
    </header>
  );
}
