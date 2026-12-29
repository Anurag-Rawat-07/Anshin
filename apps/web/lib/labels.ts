import type { AlarmVerdict, Escalation, JourneyState, LadderPerson } from "./types";
import { clock } from "./utils";

/**
 * Plain-English labels for the staff screens. The engine's names (VERIFY_CALLER,
 * check_slots, ...) stay visible in small monospace where it helps to see the mechanics.
 */

/** What Anshin is doing with the caller right now. */
export const STATE_NOW: Record<JourneyState, string> = {
  VERIFY_CALLER: "Checking who's calling",
  COLLECT_DETAILS: "Understanding the request",
  OFFER_AND_BOOK: "Offering times",
  CONFIRM_WHATSAPP: "Sending the confirmation",
  REMIND_RESCHEDULE: "Booked, reminder due",
  QUEUE_VISIT_DAY: "Visit day",
  FOLLOW_UP: "Following up after the visit",
  ESCALATED: "With a person",
};

/** Short step names for the journey stepper. */
export const STATE_STEP: Record<JourneyState, string> = {
  VERIFY_CALLER: "Verify",
  COLLECT_DETAILS: "Details",
  OFFER_AND_BOOK: "Book",
  CONFIRM_WHATSAPP: "Confirm",
  REMIND_RESCHEDULE: "Reminder",
  QUEUE_VISIT_DAY: "Visit day",
  FOLLOW_UP: "Follow-up",
  ESCALATED: "With a person",
};

export function stateNow(s: JourneyState | null | undefined): string {
  return s ? STATE_NOW[s] : "Not identified yet";
}

const PERSON: Record<LadderPerson, string> = {
  duty_nurse: "Duty nurse",
  backup_nurse: "Backup nurse",
};

/** Who was rung and when: "Duty nurse rung at 10:02 · Backup nurse rung 3 times, last at 10:03". */
export function rungText(rung: Escalation["rung_to"]): string {
  return rung
    .map(({ to, times, last_at }) =>
      times > 1
        ? `${PERSON[to]} rung ${times} times, last at ${clock(last_at)}`
        : `${PERSON[to]} rung at ${clock(last_at)}`,
    )
    .join(" · ");
}

/** What an alarm was, in the nurse's words. */
export const VERDICT: Record<AlarmVerdict, string> = {
  emergency: "Real emergency",
  worry: "Honest worry",
  misuse: "Misuse",
};
export const VERDICTS = Object.keys(VERDICT) as AlarmVerdict[];

/** "1 real emergency, 2 misuse", without the ones that are zero. */
export function verdictCounts(n: Record<AlarmVerdict, number>): string {
  return VERDICTS.filter((v) => n[v] > 0)
    .map((v) => `${n[v]} ${VERDICT[v].toLowerCase()}`)
    .join(", ");
}

/** After this many in 30 days, a person speaks with the caller. The number is never blocked. */
const MISUSE_LIMIT = 3;
export function needsTalk(e: Escalation): boolean {
  return (e.earlier_alarms?.misuse ?? 0) + Number(e.verdict === "misuse") >= MISUSE_LIMIT;
}

/** How a call ended, in the words the front desk would use. */
export const OUTCOME: Record<
  string,
  { label: string; tone: "success" | "warning" | "danger" | "muted" }
> = {
  booked: { label: "Booked", tone: "success" },
  rescheduled: { label: "Moved", tone: "success" },
  escalated: { label: "Sent to nurse", tone: "danger" },
  callback: { label: "Callback promised", tone: "warning" },
  info: { label: "Answered a question", tone: "muted" },
};

export function outcomeOf(outcome: string | null | undefined) {
  return (outcome && OUTCOME[outcome]) || { label: outcome ?? "Ended", tone: "muted" as const };
}

/** What a tool call meant, for the call detail's activity log. */
export const TOOL_LABEL: Record<string, string> = {
  verify_caller: "Checked who's calling",
  register_patient: "Registered a new patient",
  lookup_patient: "Looked up the patient record",
  check_slots: "Looked for free times",
  book_slot: "Booked the slot",
  reschedule: "Moved the appointment",
  send_confirmation: "Sent a WhatsApp update",
  queue_status: "Checked the token queue",
  report_status: "Checked if a report is ready",
  bill_estimate: "Gave a price estimate",
  create_callback: "Asked the front desk to call back",
  escalate: "Handed over to a person",
  hospital_info: "Checked the hospital's documents",
};

/** Seeded demo calls have ids `call_*`; calls made in this session are `anshin-call-*`. */
export function isSample(callId: string | null | undefined): boolean {
  return !!callId && callId.startsWith("call_");
}
