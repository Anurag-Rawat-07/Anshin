// Mirrors docs/CONTRACTS.md and packages/anshin_core/anshin_core/models.py.
// Change all three in the same PR.

export type KeyName = "LLM" | "WHATSAPP" | "SARVAM" | "PII";
export type Urgency = "LOW" | "MEDIUM" | "HIGH";
export type JourneyState =
  | "VERIFY_CALLER"
  | "COLLECT_DETAILS"
  | "OFFER_AND_BOOK"
  | "CONFIRM_WHATSAPP"
  | "REMIND_RESCHEDULE"
  | "QUEUE_VISIT_DAY"
  | "FOLLOW_UP"
  | "ESCALATED";
export type Channel = "voice" | "whatsapp" | "app" | "dashboard" | "sms";
export type Actor = "caller" | "agent" | "system" | "staff";
export type Lang = "kn" | "hi" | "en";

export const HAPPY_PATH: JourneyState[] = [
  "VERIFY_CALLER",
  "COLLECT_DETAILS",
  "OFFER_AND_BOOK",
  "CONFIRM_WHATSAPP",
  "REMIND_RESCHEDULE",
  "QUEUE_VISIT_DAY",
  "FOLLOW_UP",
];

export interface KeyStatus {
  name: KeyName;
  set: boolean;
  env: string[];
  feature: string;
  fallback: string;
}

export type ServiceHealth = "ok" | "down" | "unknown";

/** 0 = Monday. Times are "HH:MM" in the clinic's own time. */
export interface ClinicHours {
  days: number[];
  start: string;
  end: string;
}

/** One doctor of a clinic's own list. `by_reason`: Anshin can choose this department from the
 *  reason of the visit; otherwise only when the caller names the department or the doctor. */
export interface ClinicDoctor {
  name: string;
  department: string;
  hours: ClinicHours[];
  minutes: number;
  languages: string[];
  qualification: string;
  by_reason: boolean;
  slots_per_week: number;
}

/** POST /api/clinic/preview: what the sheet says. `row` as Excel counts; 0 = the whole sheet. */
export interface ClinicPreview {
  clinic_name: string | null;
  doctors: ClinicDoctor[];
  problems: { row: number; text: string }[];
}

/** GET /api/clinic: who Anshin works for now. `uploaded` is false for the demo hospital. */
export interface ClinicNow {
  name: string;
  uploaded: boolean;
  doctors: { name: string; department: string; free_this_week: number }[];
}

/** Speech readiness (Sarvam): "ready" when SARVAM_API_KEY is set, else "down". */
export interface SpeechStatus {
  status: "loading" | "ready" | "down";
  models: Record<string, string>;
}

export interface StatusResponse {
  keys: Record<KeyName, KeyStatus>;
  services: {
    api: ServiceHealth;
    postgres: ServiceHealth;
    redis: ServiceHealth;
    safety: ServiceHealth;
    livekit: ServiceHealth;
    speech: SpeechStatus;
    /** mode: ready | demo_script (no LLM key) | listen_only (no key, DEMO_SCRIPT off) | error */
    agent: { status: string; mode?: string; missing_keys?: string[]; ts?: number };
    /** approved documents in pgvector (A3.4); the embedding model downloads on first start */
    rag: { status: "loading" | "ready" | "down"; chunks: number };
  };
  chaos: Record<string, boolean>;
  /** demo_script: no LLM key and DEMO_SCRIPT on, so the rule-based demo script answers */
  llm: { provider: string; model: string; demo_script: boolean };
  hospital_id: string;
}

export interface Stats {
  calls_today: number;
  live_calls: number;
  bookings_today: number;
  sent_to_nurse_today: number;
  open_escalations: number;
  open_callbacks: number;
  /** Urgent cases in the window (B-07); sample rows never rang and do not count. */
  urgent_cases: number;
  /** From the first ring until a person was in the call. null: nobody joined one yet. */
  median_time_to_person_s: number | null;
  /** Past their time with no person and no callback. Must be 0. */
  dropped_handoffs: number;
  p50_turn_ms: number | null;
  p95_turn_ms: number | null;
  budget_ms: number;
  window_hours: number;
}

export interface CallSummary {
  id: string;
  journey_id: string | null;
  channel: Channel;
  lang: string;
  status: "live" | "ended";
  outcome: string | null;
  started_at: string;
  duration_s: number | null;
  caller_relation: string | null;
  patient_masked: string;
  state: JourneyState | null;
  urgency: Urgency | null;
}

export interface TranscriptLine {
  seq: number;
  ts: string;
  speaker: "caller" | "agent";
  text: string;
  translation_en?: string | null;
  interrupted: boolean;
  sources: string[];
}

export interface ToolCall {
  tool_call_id: string;
  tool: string;
  args: Record<string, unknown>;
  ok: boolean | null;
  ms: number | null;
  reason: string | null;
  result: Record<string, unknown> | null;
  holding_line_played?: boolean;
  proposed_at?: string;
}

export interface StageTimings {
  call_id?: string;
  turn: number;
  end_of_turn_ms: number | null;
  transcript_ms: number | null;
  safety_ms: number | null;
  llm_first_sentence_ms: number | null;
  filter_first_audio_ms: number | null;
  total_ms: number | null;
  budget_ms: number;
}

export interface HandoffSummary {
  patient_label: string;
  caller_relation: string;
  lang: string;
  urgency: Urgency;
  reason: string;
  what_was_happening: string;
  last_utterances: string[];
  /** What the caller said after the handoff, the last ten. */
  said_while_waiting?: string[];
}

export type LadderPerson = "duty_nurse" | "backup_nurse";

export interface Escalation {
  id: string;
  /** null: the caller was not identified */
  journey_id: string | null;
  call_id: string | null;
  urgency: Urgency;
  target: "duty_nurse" | "front_desk";
  status: "open" | "accepted" | "closed";
  reason: string;
  summary: Partial<HandoffSummary>;
  created_at: string;
  accepted_by: string | null;
  accepted_at: string | null;
  /** Handoff ladder (B-07): people are being rung until one is in the call. */
  ringing: boolean;
  /** null: never on the ladder (front desk, sample rows) */
  ringing_since: string | null;
  /** 0 not rung, 1 nurse, 2 backup, 3 callback open */
  ladder_step: number;
  rung_to: { to: LadderPerson; first_at: string; last_at: string; times: number }[];
  joined_at: string | null;
  call_live: boolean;
  /** The number the caller used, else the patient's. Reveal with `escalation_id`. */
  phone_masked: string | null;
  callback: { id: string; status: string; due_at: string | null } | null;
  /** What the alarm was. Only the person who closes the case says it. */
  verdict: AlarmVerdict | null;
  /** Calls to the nurse from the same number in the 30 days before; null: number not known. */
  earlier_alarms: ({ times: number } & Record<AlarmVerdict, number>) | null;
}

export type AlarmVerdict = "emergency" | "worry" | "misuse";

/** POST /api/dashboard/escalations/{id}/join: a staff token for the live call's room. */
export interface StaffJoinResponse {
  token: string;
  room: string;
  identity: string;
  /** Same rule as LivekitTokenResponse.url. */
  url: string | null;
}

/** POST /api/dashboard/escalations/{id}/resolve body `resume`. */
export type ResolveMode = "previous" | "close";

export interface CallDetail {
  call: {
    id: string;
    channel: Channel;
    lang: string;
    room: string | null;
    status: "live" | "ended";
    outcome: string | null;
    started_at: string;
    duration_s: number | null;
    caller_relation: string | null;
  };
  journey: {
    id: string;
    state: JourneyState;
    urgency: Urgency;
    version: number;
    summary: string | null;
    /** Caller's language, fixed once per call (first-utterance detection or keypad). */
    lang: Lang | null;
  } | null;
  patient: {
    id: string;
    name_masked: string;
    phone_masked: string;
    age: number | null;
    gender: string | null;
    preferred_lang: string;
  } | null;
  transcript: TranscriptLine[];
  tools: ToolCall[];
  events: {
    seq: number;
    type: EventType;
    actor: Actor;
    channel: Channel;
    ts: string;
    payload: Record<string, unknown>;
  }[];
  timings: StageTimings[];
  escalation: Escalation | null;
}

export interface LatencyResponse {
  target_ms: number;
  budget_ms: number;
  p50_ms: number | null;
  p95_ms: number | null;
  within_budget_pct: number | null;
  turns: StageTimings[];
}

export interface SimMessage {
  id: number;
  channel: "whatsapp" | "sms";
  direction: "in" | "out";
  body: string;
  status: string;
  created_at: string;
  /** Outbox template for delivered updates (rendered as a card); null for chat replies. */
  template?: OutboxTemplate | null;
}

export type OutboxTemplate =
  | "booking_confirmed"
  | "prep_instructions"
  | "token_update"
  | "reschedule_link"
  | "callback_created"
  | "visit_reminder"
  | "visit_notes"
  | "medicine_reminder"
  | "seed";

export type OutboxStatus = "pending" | "sent" | "delivered" | "read" | "failed";

/** GET /api/dashboard/outbox: an update sent to a patient (J4.2). */
/** GET /api/dashboard/demo-codes: a code that the SMS mock "sent". Only in the demo. */
export interface DemoCode {
  id: string;
  code: string;
  to_last4: string;
  call_id: string | null;
  expires_at: string;
}

export interface OutboxItem {
  id: string;
  journey_id: string | null;
  channel: "whatsapp" | "sms";
  template: OutboxTemplate | string;
  status: OutboxStatus;
  /** Set on an SMS that replaced an undelivered WhatsApp message (the "SMS fallback"). */
  fallback_of: string | null;
  attempts: number;
  last_error: string | null;
  patient_masked: string;
  created_at: string;
  sent_at: string | null;
}

/** GET /api/dashboard/callbacks: the front desk's callback list (J4.3). */
export interface CallbackTicket {
  id: string;
  journey_id: string | null;
  call_id: string | null;
  /** The urgent case this ticket belongs to (B-07): one ticket per case. */
  escalation_id: string | null;
  /** null when the caller was never identified (no journey) */
  patient_id: string | null;
  patient_masked: string | null;
  /** The number the caller used (kept only while the ticket is open), else the patient's. */
  phone_masked: string | null;
  /** language to call back in: the journey's, else the patient's preferred one */
  lang: Lang | null;
  reason: string;
  details: string;
  status: string;
  due_at: string | null;
  created_at: string;
}

export interface WhatsAppThread {
  /** The patient's id, or the number's own id (`ci_…`) while it is not on record. */
  thread_id: string;
  /** null: a number that wrote to us and is not on record yet */
  patient_id: string | null;
  name_masked: string | null;
  phone_masked: string;
  lang: Lang;
  messages: number;
  last: SimMessage | null;
}

/** POST /api/whatsapp/messages and /api/whatsapp/threads/{patient_id}/messages */
export interface WhatsAppSendResponse {
  /** Changes from `ci_…` to the patient's id when the turn registers the sender. */
  thread_id: string;
  inbound: SimMessage;
  reply: SimMessage;
}

export interface PatientHome {
  patient: { id: string; first_name: string; lang: Lang };
  journey: { state: JourneyState; urgency: Urgency } | null;
  appointment: {
    id: string;
    start: string;
    reason: string;
    doctor: string | null;
    department: string | null;
  } | null;
  /** Visit day only. */
  queue: { token: number; now_serving: number; ahead: number; leave_by: string } | null;
  /** `times`: morning | afternoon | evening | night */
  medicines: { name: string; instructions: string; times: string[] }[];
  /** The journey state allows the reschedule tool (the guard still decides). */
  can_reschedule: boolean;
  /** The journey is ESCALATED: changes wait for staff. */
  paused: boolean;
}

/** GET /api/patient/{patient_id}/slots */
export interface PatientSlots {
  appointment_id: string;
  slots: { id: string; start: string }[];
}

export type RescheduleError = "paused" | "not_now" | "slot_taken" | "callback" | "unavailable";

/** POST /api/patient/{patient_id}/reschedule */
export interface RescheduleResponse {
  ok: boolean;
  error: RescheduleError | null;
  appointment: PatientHome["appointment"];
  confirmation_queued: boolean;
}

/** POST /api/livekit/token */
export interface LivekitTokenResponse {
  token: string;
  room: string;
  identity: string;
  /** LiveKit Cloud: the wss:// URL to connect to. Local dev server: null, and the browser
   *  uses NEXT_PUBLIC_LIVEKIT_URL. */
  url: string | null;
  voice: "loading" | "ready" | "down";
  agent_ready: boolean;
  missing_keys: string[];
}

export interface ChaosResponse {
  flags: Record<string, boolean>;
  info: Record<string, string>;
}

// ----- Live events on /ws/dashboard -----

export type EventType =
  | "system.heartbeat"
  | "call.started"
  | "call.ended"
  | "turn.transcript"
  | "turn.reply"
  | "tool.proposed"
  | "tool.result"
  | "journey.state_changed"
  | "urgency.changed"
  | "escalation.created"
  | "escalation.updated"
  | "stage.timing"
  | "whatsapp.message"
  | "outbox.sent"
  | "visit.notes";

export type MedicineTime = "morning" | "afternoon" | "night";

/** One line of a doctor's visit notes (A5.1); reminders copy it as typed. */
export interface Medicine {
  name: string;
  instructions: string;
  times: MedicineTime[];
  days: number;
}

/** `visit.notes` payload and the body of POST /api/dashboard/journeys/{id}/visit-notes. */
export interface VisitNotes {
  doctor: string;
  medicines: Medicine[];
  note: string;
  start: string | null;
  staff: string | null;
}

export interface LiveEvent<P = Record<string, unknown>> {
  type: EventType;
  ts: string;
  hospital_id: string;
  journey_id: string | null;
  call_id: string | null;
  seq: number | null;
  channel: Channel | null;
  actor: Actor | null;
  payload: P;
  replay?: boolean;
}

// Typed payloads (mirror PAYLOADS in anshin_core/models.py).

export type CallOutcome =
  "booked" | "escalated" | "callback" | "info" | "abandoned" | "rescheduled";

export interface SafetySignal {
  source: "keyword" | "classifier" | "voice_distress" | "human_request";
  urgency: Urgency;
  detail: string;
  lang: string | null;
}

export interface EventPayloads {
  "system.heartbeat": { clients?: number; hello?: boolean };
  "call.started": { channel: Channel; lang: string; room: string | null; caller_masked: string };
  "call.ended": { duration_s: number; outcome: CallOutcome };
  "turn.transcript": {
    turn: number;
    text: string;
    lang: string;
    final: boolean;
    translation_en: string | null;
  };
  "turn.reply": {
    turn: number;
    text: string;
    interrupted: boolean;
    sources: string[];
    translation_en: string | null;
  };
  "tool.proposed": { tool_call_id: string; tool: string; args: Record<string, unknown> };
  "tool.result": {
    tool_call_id: string;
    tool: string;
    ok: boolean;
    ms: number;
    result: Record<string, unknown> | null;
    reason: string | null;
    holding_line_played: boolean;
  };
  "journey.state_changed": {
    from: JourneyState;
    to: JourneyState;
    version: number;
    actor: Actor;
    reason: string;
  };
  "urgency.changed": { from: Urgency; to: Urgency; reason: string; signals: SafetySignal[] };
  "escalation.created": {
    escalation_id: string;
    urgency: Urgency;
    target: "duty_nurse" | "front_desk";
    summary: string;
  };
  "escalation.updated": {
    escalation_id: string;
    action:
      "ringing" | "callback" | "accepted" | "waiting" | "joined" | "words" | "stopped" | "closed";
    /** Who was rung just now. */
    ringing: LadderPerson[];
    ladder_step: number;
    urgency: Urgency;
    target: "duty_nurse" | "front_desk";
    callback_id: string | null;
    summary: string;
  };
  "stage.timing": StageTimings;
  "whatsapp.message": {
    direction: "in" | "out";
    thread: string;
    body: string;
    status: "queued" | "sent" | "delivered" | "read" | "failed";
  };
  "outbox.sent": {
    outbox_id: string;
    channel: "whatsapp" | "sms";
    status: "sent" | "delivered" | "read" | "failed" | "fallback";
    fallback_of: string | null;
  };
  "visit.notes": {
    doctor: string;
    medicines: Medicine[];
    note: string;
    start: string | null;
    staff: string | null;
  };
}

/** Narrow a LiveEvent by type: `if (isEvent(e, "urgency.changed")) e.payload.to`. */
export function isEvent<K extends EventType>(
  e: LiveEvent<unknown>,
  type: K,
): e is LiveEvent<EventPayloads[K]> & { type: K } {
  return e.type === type;
}

// ----- LiveKit data topics (agent <-> browser) -----

export interface DtmfMessage {
  digit: string;
  /** From the language buttons: never a digit of a code. */
  language?: boolean;
}

export interface CaptionMessage {
  speaker: "caller" | "agent";
  text: string;
  final: boolean;
}

export interface AgentStatusMessage {
  voice: "loading" | "ready" | "down";
  llm: boolean;
  lang: Lang | null;
  lang_locked: boolean;
  message: string | null;
}

/** Topic `handoff` (api -> browser and agent), during an urgent case (B-07). */
export interface HandoffMessage {
  state: "ringing_nurse" | "ringing_backup" | "late" | "joined" | "closed";
}

/** POST /api/dev/replay (dev only): seeded events re-broadcast on /ws/dashboard. */
export interface DevReplayResponse {
  started: boolean;
  events: number;
  duration_s: number;
}

/** A WhatsApp update queued in the outbox (once per idempotency key: `queued` is false
 *  when the same update was already sent). */
export interface QueuedMessage {
  outbox_id: string;
  channel: "whatsapp";
  queued: boolean;
  body: string;
}

export type JourneyStep = "night_before" | "visit_day" | "medicine_reminders";

/** POST /api/dev/journey-step: `error` instead of `state`/`messages` when the journey
 *  is not ready for the step (e.g. ESCALATED, no appointment, no visit notes). */
export interface JourneyStepResponse {
  patient_id: string;
  journey_id: string;
  state?: JourneyState;
  messages?: QueuedMessage[];
  error?: string;
}

/** POST /api/dashboard/journeys/{id}/visit-notes */
export interface VisitNotesResponse {
  journey_id: string;
  state: JourneyState;
  messages: QueuedMessage[];
}

/** POST /api/translate: English view of patient messages for the demo (patients always get
 *  their own language). `source` null with `en` null: no stored English and no LLM key. */
export interface TranslateItem {
  text: string;
  en: string | null;
  source: "same" | "known" | "llm" | null;
}

export interface TranslateResponse {
  items: TranslateItem[];
}
