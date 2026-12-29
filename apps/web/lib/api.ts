import type {
  AlarmVerdict,
  CallbackTicket,
  CallDetail,
  CallSummary,
  ChaosResponse,
  ClinicDoctor,
  ClinicNow,
  ClinicPreview,
  DemoCode,
  DevReplayResponse,
  Escalation,
  JourneyStep,
  JourneyStepResponse,
  Lang,
  LatencyResponse,
  LivekitTokenResponse,
  MedicineTime,
  OutboxItem,
  PatientHome,
  PatientSlots,
  RescheduleResponse,
  ResolveMode,
  SimMessage,
  StaffJoinResponse,
  Stats,
  StatusResponse,
  TranslateResponse,
  VisitNotes,
  VisitNotesResponse,
  WhatsAppSendResponse,
  WhatsAppThread,
} from "./types";

// Inlined at build time. The browser talks to the host-published API port.
export const API_URL = process.env.NEXT_PUBLIC_API_URL ?? "http://localhost:8000";
export const LIVEKIT_URL = process.env.NEXT_PUBLIC_LIVEKIT_URL ?? "ws://localhost:7880";

export class ApiError extends Error {
  constructor(
    public status: number,
    message: string,
  ) {
    super(message);
  }
}

async function req<T>(path: string, init?: RequestInit): Promise<T> {
  const res = await fetch(`${API_URL}${path}`, {
    ...init,
    headers: { "Content-Type": "application/json", ...(init?.headers ?? {}) },
    cache: "no-store",
  });
  if (!res.ok) throw new ApiError(res.status, `${res.status} ${await res.text()}`);
  return res.json() as Promise<T>;
}

/** Whose field: a patient's, or the number to call for a case or a callback. */
export type RevealTarget =
  { patient_id: string } | { escalation_id: string } | { callback_id: string };

const post = <T>(path: string, body: unknown) =>
  req<T>(path, { method: "POST", body: JSON.stringify(body) });

export const api = {
  status: () => req<StatusResponse>("/status"),
  stats: () => req<Stats>("/api/dashboard/stats"),
  calls: () => req<CallSummary[]>("/api/dashboard/calls"),
  call: (id: string) => req<CallDetail>(`/api/dashboard/calls/${encodeURIComponent(id)}`),
  nurseQueue: () => req<Escalation[]>("/api/dashboard/nurse-queue"),
  acceptEscalation: (id: string, staff = "nurse-on-duty") =>
    post<Escalation>(`/api/dashboard/escalations/${id}/accept`, { staff }),
  joinEscalation: (id: string, staff = "nurse-on-duty") =>
    post<StaffJoinResponse>(`/api/dashboard/escalations/${id}/join`, { staff }),
  resolveEscalation: (
    id: string,
    resume: ResolveMode,
    verdict: AlarmVerdict | null = null,
    staff = "nurse-on-duty",
  ) =>
    post<Escalation & { result: string }>(`/api/dashboard/escalations/${id}/resolve`, {
      staff,
      resume,
      verdict,
    }),
  latency: () => req<LatencyResponse>("/api/dashboard/latency"),
  callbacks: () => req<CallbackTicket[]>("/api/dashboard/callbacks"),
  outbox: (limit = 20) => req<OutboxItem[]>(`/api/dashboard/outbox?limit=${limit}`),
  closeCallback: (id: string, staff = "nurse-on-duty") =>
    post<{ id: string; status: string }>(`/api/dashboard/callbacks/${id}/close`, { staff }),
  reveal: (of: RevealTarget, field: "name" | "phone" | "dob" | "abha_number") =>
    post<{ value: string | null; logged: boolean }>("/api/audit/reveal", { ...of, field }),
  chaos: () => req<ChaosResponse>("/api/chaos"),
  setChaos: (flag: string, enabled: boolean) =>
    req<{ flags: Record<string, boolean> }>(`/api/chaos/${flag}`, {
      method: "PUT",
      body: JSON.stringify({ enabled }),
    }),
  devReplay: (speed = 4) => post<DevReplayResponse>("/api/dev/replay", { speed }),
  journeyStep: (patient_id: string, step: JourneyStep, time: MedicineTime | null = null) =>
    post<JourneyStepResponse>("/api/dev/journey-step", { patient_id, step, time }),
  saveVisitNotes: (journeyId: string, notes: Omit<VisitNotes, "start">) =>
    post<VisitNotesResponse>(
      `/api/dashboard/journeys/${encodeURIComponent(journeyId)}/visit-notes`,
      notes,
    ),
  demoCodes: (callId?: string) =>
    req<DemoCode[]>(
      `/api/dashboard/demo-codes${callId ? `?call_id=${encodeURIComponent(callId)}` : ""}`,
    ),
  clinic: () => req<ClinicNow>("/api/clinic"),
  clinicPreview: (file: File) =>
    req<ClinicPreview>(`/api/clinic/preview?filename=${encodeURIComponent(file.name)}`, {
      method: "POST",
      headers: { "Content-Type": "application/octet-stream" },
      body: file,
    }),
  useClinic: (clinic_name: string, doctors: ClinicDoctor[]) =>
    post<ClinicNow>("/api/clinic", { clinic_name, doctors }),
  resetClinic: () => post<ClinicNow>("/api/clinic/reset", {}),
  livekitToken: (lang: string, caller_patient_id: string | null = null, display_name = "Caller") =>
    post<LivekitTokenResponse>("/api/livekit/token", { lang, display_name, caller_patient_id }),
  waThreads: () => req<WhatsAppThread[]>("/api/whatsapp/threads"),
  waThread: (id: string) => req<SimMessage[]>(`/api/whatsapp/threads/${id}`),
  waSend: (pid: string, body: string) =>
    post<WhatsAppSendResponse>(`/api/whatsapp/threads/${pid}/messages`, { body }),
  waSendFrom: (phone: string, body: string) =>
    post<WhatsAppSendResponse>("/api/whatsapp/messages", { phone, body }),
  patientHome: (pid: string) => req<PatientHome>(`/api/patient/${pid}/home`),
  patientSlots: (pid: string) => req<PatientSlots>(`/api/patient/${pid}/slots`),
  reschedule: (pid: string, appointment_id: string, slot_id: string, lang: Lang) =>
    post<RescheduleResponse>(`/api/patient/${pid}/reschedule`, { appointment_id, slot_id, lang }),
  callStaff: (pid: string, lang?: Lang) =>
    post<{ ticket_id: string; within_minutes: number }>(`/api/patient/${pid}/call-staff`, {
      lang,
    }),
  translate: (texts: string[]) => post<TranslateResponse>("/api/translate", { texts }),
  requestOtp: (phone: string) =>
    post<{ otp_id: string; demo_code: string; expires_in_s: number }>("/api/otp/request", {
      phone,
    }),
};
