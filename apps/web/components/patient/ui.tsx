"use client";

import Link from "next/link";
import { useEffect, useState } from "react";
import {
  BatteryFull,
  ChevronLeft,
  House,
  Loader2,
  CalendarDays,
  Headset,
  Pill,
  SignalHigh,
  Wifi,
  type LucideIcon,
} from "lucide-react";
import { useT } from "@/lib/i18n";
import { dayNumber, month, weekday } from "@/lib/patient";
import type { Lang } from "@/lib/types";
import { cn } from "@/lib/utils";

/**
 * Patient app building blocks (J5.1). Apple-style: grouped grey background, white cards,
 * one coloured icon per action, and every action reads from its icon and colour alone
 * (the text under it is a help, not a requirement).
 */

export type Tone = "teal" | "green" | "orange" | "blue" | "indigo" | "red" | "grey";

const TONE: Record<Tone, { solid: string; soft: string; text: string }> = {
  teal: { solid: "bg-ios-teal", soft: "bg-ios-teal-soft", text: "text-ios-teal" },
  green: { solid: "bg-ios-green", soft: "bg-ios-green-soft", text: "text-ios-green" },
  orange: { solid: "bg-ios-orange", soft: "bg-ios-orange-soft", text: "text-ios-orange" },
  blue: { solid: "bg-ios-blue", soft: "bg-ios-blue-soft", text: "text-ios-blue" },
  indigo: { solid: "bg-ios-indigo", soft: "bg-ios-indigo-soft", text: "text-ios-indigo" },
  red: { solid: "bg-ios-red", soft: "bg-ios-red-soft", text: "text-ios-red" },
  grey: { solid: "bg-ios-tertiary", soft: "bg-ios-fill", text: "text-ios-secondary" },
};
export const tone = (t: Tone) => TONE[t];

/** A rounded square in the action's colour with a white glyph (like iOS Settings). */
export function IconTile({
  icon: Icon,
  t,
  size = "md",
  soft = false,
}: {
  icon: LucideIcon;
  t: Tone;
  size?: "sm" | "md" | "lg" | "xl";
  soft?: boolean;
}) {
  const box = {
    sm: "h-8 w-8 rounded-[9px]",
    md: "h-11 w-11 rounded-xl",
    lg: "h-14 w-14 rounded-2xl",
    xl: "h-20 w-20 rounded-full",
  }[size];
  const glyph = { sm: "h-[18px] w-[18px]", md: "h-6 w-6", lg: "h-7 w-7", xl: "h-10 w-10" }[size];
  return (
    <span
      aria-hidden
      className={cn(
        "grid shrink-0 place-items-center",
        box,
        soft ? cn(TONE[t].soft, TONE[t].text) : cn(TONE[t].solid, "text-white"),
      )}
    >
      <Icon className={glyph} strokeWidth={2.2} />
    </span>
  );
}

export function Card({ className, children }: { className?: string; children: React.ReactNode }) {
  return <section className={cn("rounded-[22px] bg-white p-4", className)}>{children}</section>;
}

/** Like the Calendar app icon: weekday on a coloured band, then the day and month. */
export function DateTile({
  iso,
  lang,
  t = "teal",
  size = "md",
}: {
  iso: string;
  lang: Lang;
  t?: Tone;
  size?: "md" | "lg";
}) {
  return (
    <div
      className={cn(
        "shrink-0 overflow-hidden rounded-2xl bg-white text-center shadow-[0_1px_3px_rgba(0,0,0,0.12)]",
        size === "lg" ? "w-[76px]" : "w-[60px]",
      )}
    >
      <div
        className={cn(
          "py-0.5 text-[11px] font-semibold uppercase text-white",
          TONE[t].solid,
          size === "lg" && "py-1 text-xs",
        )}
      >
        {weekday(iso, lang)}
      </div>
      <div
        className={cn(
          "font-semibold tabular-nums leading-none text-ios-label",
          size === "lg" ? "pt-2 text-[34px]" : "pt-1.5 text-[26px]",
        )}
      >
        {dayNumber(iso)}
      </div>
      <div className="pb-1.5 pt-0.5 text-[11px] text-ios-secondary">{month(iso, lang)}</div>
    </div>
  );
}

/** A big square action: coloured icon on top, a short word under it. */
export function ActionTile({
  icon,
  t,
  label,
  onClick,
  href,
  disabled,
  badge: Badge,
}: {
  icon: LucideIcon;
  t: Tone;
  label: string;
  onClick?: () => void;
  href?: string;
  disabled?: boolean;
  /** a small glyph on the corner, e.g. a lock when the action is paused */
  badge?: LucideIcon;
}) {
  const body = (
    <>
      <span className="relative">
        <IconTile icon={icon} t={disabled ? "grey" : t} size="lg" />
        {Badge && (
          <span className="absolute -bottom-1 -right-1 grid h-6 w-6 place-items-center rounded-full border-2 border-white bg-ios-orange text-white">
            <Badge className="h-3.5 w-3.5" strokeWidth={2.6} />
          </span>
        )}
      </span>
      <span className="text-center text-[15px] font-semibold leading-tight text-ios-label">
        {label}
      </span>
    </>
  );
  const cls = cn(
    "flex min-h-[124px] flex-col items-center justify-center gap-2.5 rounded-[22px] bg-white p-3 transition-transform active:scale-[0.97]",
    disabled && "opacity-60",
  );
  if (href)
    return (
      <Link href={href} className={cls}>
        {body}
      </Link>
    );
  return (
    <button type="button" onClick={onClick} className={cls} aria-disabled={disabled}>
      {body}
    </button>
  );
}

/** Full-width pill button. */
export function BigButton({
  icon: Icon,
  t = "teal",
  children,
  onClick,
  disabled,
  busy,
  variant = "solid",
}: {
  icon?: LucideIcon;
  t?: Tone;
  children: React.ReactNode;
  onClick?: () => void;
  disabled?: boolean;
  busy?: boolean;
  variant?: "solid" | "soft";
}) {
  return (
    <button
      type="button"
      onClick={onClick}
      disabled={disabled || busy}
      className={cn(
        "flex h-[54px] w-full items-center justify-center gap-2 rounded-2xl text-[17px] font-semibold transition-transform active:scale-[0.98] disabled:opacity-50",
        variant === "solid" ? cn(TONE[t].solid, "text-white") : cn(TONE[t].soft, TONE[t].text),
      )}
    >
      {busy ? (
        <Loader2 className="h-5 w-5 animate-spin" strokeWidth={2.4} />
      ) : (
        Icon && <Icon className="h-5 w-5" strokeWidth={2.4} />
      )}
      {children}
    </button>
  );
}

/** Pushed-screen bar: a back chevron (top left, as on every phone) and a centred title. */
export function NavBar({ title, onBack }: { title: string; onBack: () => void }) {
  const t = useT();
  return (
    <div className="z-10 grid grid-cols-[88px_1fr_88px] items-center bg-ios-bg/85 px-2 py-2 backdrop-blur-xl sm:sticky sm:top-0">
      <button
        type="button"
        onClick={onBack}
        aria-label={t("back")}
        className="flex items-center gap-0.5 rounded-full py-1 pr-2 text-[17px] text-ios-teal active:opacity-50"
      >
        <ChevronLeft className="h-7 w-7" strokeWidth={2.4} />
        <span className="truncate">{t("back")}</span>
      </button>
      <h2 className="truncate text-center text-[17px] font-semibold text-ios-label">{title}</h2>
    </div>
  );
}

export type Tab = "home" | "visit" | "medicines" | "help";
const TABS: {
  id: Tab;
  icon: LucideIcon;
  label: "tab_home" | "tab_visit" | "tab_medicines" | "tab_help";
}[] = [
  { id: "home", icon: House, label: "tab_home" },
  { id: "visit", icon: CalendarDays, label: "tab_visit" },
  { id: "medicines", icon: Pill, label: "tab_medicines" },
  { id: "help", icon: Headset, label: "tab_help" },
];

export function TabBar({ tab, onChange }: { tab: Tab; onChange: (t: Tab) => void }) {
  const t = useT();
  return (
    <nav className="sticky bottom-0 z-10 grid grid-cols-4 border-t border-ios-separator bg-white/90 pb-[max(env(safe-area-inset-bottom),10px)] pt-1.5 backdrop-blur-xl">
      {TABS.map(({ id, icon: Icon, label }) => (
        <button
          key={id}
          type="button"
          onClick={() => onChange(id)}
          aria-current={tab === id ? "page" : undefined}
          className={cn(
            "flex flex-col items-center gap-0.5 py-1 text-[11px] font-medium",
            tab === id ? "text-ios-teal" : "text-ios-tertiary",
          )}
        >
          <Icon className="h-[26px] w-[26px]" strokeWidth={tab === id ? 2.4 : 2} />
          {t(label)}
        </button>
      ))}
    </nav>
  );
}

/** A sheet that slides up from the bottom of the phone, over a dimmed screen. */
export function Sheet({
  open,
  onClose,
  children,
}: {
  open: boolean;
  onClose: () => void;
  children: React.ReactNode;
}) {
  const t = useT();
  if (!open) return null;
  return (
    <div className="fixed inset-0 z-30 flex flex-col justify-end sm:absolute">
      <button
        type="button"
        aria-label={t("cancel")}
        onClick={onClose}
        className="absolute inset-0 bg-black/35"
      />
      <div className="relative rounded-t-[28px] bg-white px-5 pb-8 pt-2 shadow-2xl">
        <div className="mx-auto mb-4 h-1.5 w-10 rounded-full bg-ios-separator" />
        {children}
      </div>
    </div>
  );
}

function useClock() {
  const [now, setNow] = useState<string>("");
  useEffect(() => {
    const tick = () =>
      setNow(
        new Date().toLocaleTimeString("en-GB", {
          hour: "2-digit",
          minute: "2-digit",
          timeZone: "Asia/Kolkata",
        }),
      );
    tick();
    const id = setInterval(tick, 20_000);
    return () => clearInterval(id);
  }, []);
  return now;
}

/**
 * The phone. On a real phone the app fills the screen; on a laptop it sits in a device
 * frame (with a status bar) so the demo looks like the phone a patient holds.
 */
export function PhoneFrame({
  children,
  tone = "light",
}: {
  children: React.ReactNode;
  /** dark: the in-call screen (white status bar on a dark background) */
  tone?: "light" | "dark";
}) {
  const now = useClock();
  return (
    <div className="-mx-4 self-stretch sm:mx-0 sm:w-[393px] sm:shrink-0 sm:self-auto">
      <div
        className={cn(
          "relative flex min-h-[calc(100dvh-57px)] flex-col sm:h-[852px] sm:min-h-0 sm:overflow-hidden sm:rounded-[56px] sm:border-[11px] sm:border-[#1d1d1f] sm:shadow-[0_30px_60px_-20px_rgba(0,0,0,0.35)] [@media(display-mode:standalone)]:min-h-dvh [[data-standalone]_&]:min-h-dvh",
          tone === "dark" ? "bg-[#0c1615]" : "bg-ios-bg",
        )}
      >
        <div
          className={cn(
            "relative hidden h-[50px] shrink-0 items-center justify-between px-8 pt-1 text-[15px] font-semibold sm:flex",
            tone === "dark" ? "text-white" : "text-ios-label",
          )}
        >
          <span className="tabular-nums">{now}</span>
          <span className="absolute left-1/2 top-[10px] h-[32px] w-[118px] -translate-x-1/2 rounded-full bg-black" />
          <span className="flex items-center gap-1.5">
            <SignalHigh className="h-4 w-4" strokeWidth={2.6} />
            <Wifi className="h-4 w-4" strokeWidth={2.6} />
            <BatteryFull className="h-5 w-5" strokeWidth={2} />
          </span>
        </div>
        {children}
      </div>
    </div>
  );
}
