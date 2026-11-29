"use client";

import Link from "next/link";
import { usePathname } from "next/navigation";
import { cn } from "@/lib/utils";
import { KeyStatusChips } from "./KeyNotSetBanner";

const NAV = [
  { href: "/dashboard", label: "Dashboard" },
  { href: "/dashboard/nurse", label: "Nurse queue" },
  { href: "/dashboard/latency", label: "Latency" },
  { href: "/call", label: "Call" },
  { href: "/whatsapp", label: "WhatsApp" },
  { href: "/patient", label: "Patient app" },
  { href: "/dev", label: "Dev" },
];

export function AppHeader() {
  const path = usePathname();
  return (
    <header className="sticky top-0 z-20 border-b border-border bg-card/90 backdrop-blur">
      <div className="mx-auto flex max-w-7xl flex-wrap items-center gap-x-6 gap-y-2 px-4 py-2.5">
        <Link href="/dashboard" className="flex items-center gap-2">
          <span className="grid h-7 w-7 place-items-center rounded-md bg-primary text-sm font-bold text-primary-foreground">
            A
          </span>
          <span className="font-semibold tracking-tight">Anshin</span>
          <span className="hidden text-xs text-muted-foreground sm:inline">Front desk</span>
        </Link>
        <nav className="order-last -mx-1 flex w-full gap-1 overflow-x-auto text-sm sm:order-none sm:mx-0 sm:w-auto sm:flex-wrap">
          {NAV.map((n) => {
            const active =
              n.href === "/dashboard"
                ? path === "/dashboard" || path.startsWith("/dashboard/calls")
                : path.startsWith(n.href);
            return (
              <Link
                key={n.href}
                href={n.href}
                className={cn(
                  "shrink-0 whitespace-nowrap rounded-md px-2.5 py-1.5 transition-colors",
                  active
                    ? "bg-muted font-medium text-foreground"
                    : "text-muted-foreground hover:text-foreground",
                )}
              >
                {n.label}
              </Link>
            );
          })}
        </nav>
        <div className="ml-auto sm:order-last">
          <KeyStatusChips />
        </div>
      </div>
    </header>
  );
}
