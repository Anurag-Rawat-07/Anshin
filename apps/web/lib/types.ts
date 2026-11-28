// Mirrors docs/CONTRACTS.md and packages/anshin_core/anshin_core/models.py.
// Change all three in the same PR.

export type KeyName = "LLM" | "WHATSAPP";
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

/** Local speech service readiness (separate from keys: speech needs none). */
export interface SpeechStatus {
  status: "loading" | "ready" | "down";
  models: Record<string, string>;
  whisper_model?: string;
  whisper_model_kn?: string;
  whisper_fallback_model_kn?: string | null;
  whisper_fallback_model?: string | null;
  tts_engine?: string;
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
    agent: { status: string; mode?: string; missing_keys?: string[]; ts?: number };
  };
  chaos: Record<string, boolean>;
  llm: { provider: string; model: string };
  hospital_id: string;
}

export interface Stats {
  calls_today: number;
  live_calls: number;
  bookings_today: number;
  sent_to_nurse_today: number;
  open_escalations: number;
  open_callbacks: number;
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
}

export interface Escalation {
  id: string;
  journey_id: string;
  call_id: string | null;
  urgency: Urgency;
  target: "duty_nurse" | "front_desk";
  status: "open" | "accepted" | "closed";
  reason: string;
  summary: Partial<HandoffSummary>;
  created_at: string;
  accepted_by: string | null;
  accepted_at: string | null;
}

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
}

export interface WhatsAppThread {
  patient_id: string;
  name_masked: string;
  phone_masked: string;
  lang: Lang;
  messages: number;
  last: SimMessage | null;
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
  queue: { token: number; now_serving: number; ahead: number; leave_by: string } | null;
  medicines: { name: string; instructions: string; times: string[] }[];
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
  | "stage.timing"
  | "whatsapp.message"
  | "outbox.sent";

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
