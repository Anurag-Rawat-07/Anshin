import type { Lang } from "./types";

/** Patient app (J5.1) formatting. Every time is shown in IST, in the patient's language. */

const TZ = "Asia/Kolkata";
const LOCALE: Record<Lang, string> = { en: "en-IN", kn: "kn-IN", hi: "hi-IN" };

const fmt = (iso: string | Date, lang: Lang, opts: Intl.DateTimeFormatOptions) =>
  new Intl.DateTimeFormat(LOCALE[lang], { timeZone: TZ, ...opts }).format(new Date(iso));

export const time = (iso: string, lang: Lang) =>
  fmt(iso, lang, { hour: "numeric", minute: "2-digit" });
export const weekday = (iso: string, lang: Lang) => fmt(iso, lang, { weekday: "short" });
export const month = (iso: string, lang: Lang) => fmt(iso, lang, { month: "short" });
/** Day of the month in Latin digits (the same in every language, like a calendar). */
export const dayNumber = (iso: string) => fmt(iso, "en", { day: "numeric" });
export const longDate = (iso: string | Date, lang: Lang) =>
  fmt(iso, lang, { weekday: "long", day: "numeric", month: "long" });

/** "2026-11-29" in IST: groups slots by day and compares days. */
export const dayKey = (iso: string | Date) =>
  new Intl.DateTimeFormat("en-CA", { timeZone: TZ }).format(new Date(iso));

/** 0 = today, 1 = tomorrow, ... (IST calendar days). */
export function daysFromToday(iso: string): number {
  const a = new Date(dayKey(iso)).getTime();
  const b = new Date(dayKey(new Date())).getTime();
  return Math.round((a - b) / 86_400_000);
}

export type TimeOfDay = "morning" | "afternoon" | "evening" | "night";
export const TIMES_OF_DAY: TimeOfDay[] = ["morning", "afternoon", "evening", "night"];

/** A medicine time ("morning", or a clock time like "20:00") as a time of day. */
export function timeOfDay(t: string): TimeOfDay | null {
  const v = t.trim().toLowerCase();
  if ((TIMES_OF_DAY as string[]).includes(v)) return v as TimeOfDay;
  const m = /^(\d{1,2}):\d{2}$/.exec(v);
  if (!m) return null;
  const h = Number(m[1]);
  return h < 11 ? "morning" : h < 16 ? "afternoon" : h < 20 ? "evening" : "night";
}
