import type {
  CallDetail,
  CallSummary,
  ChaosResponse,
  Escalation,
  LatencyResponse,
  PatientHome,
  SimMessage,
  Stats,
  StatusResponse,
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
  latency: () => req<LatencyResponse>("/api/dashboard/latency"),
  reveal: (patient_id: string, field: "name" | "phone" | "dob" | "abha_number") =>
    post<{ value: string | null; logged: boolean }>("/api/audit/reveal", { patient_id, field }),
  chaos: () => req<ChaosResponse>("/api/chaos"),
  setChaos: (flag: string, enabled: boolean) =>
    req<{ flags: Record<string, boolean> }>(`/api/chaos/${flag}`, {
      method: "PUT",
      body: JSON.stringify({ enabled }),
    }),
  livekitToken: (lang: string, display_name = "Caller") =>
    post<{
      token: string;
      room: string;
      identity: string;
      voice: "loading" | "ready" | "down";
      agent_ready: boolean;
      missing_keys: string[];
    }>("/api/livekit/token", { lang, display_name }),
  waThreads: () => req<WhatsAppThread[]>("/api/whatsapp/threads"),
  waThread: (pid: string) => req<SimMessage[]>(`/api/whatsapp/threads/${pid}`),
  waSend: (pid: string, body: string) =>
    post<{ inbound: SimMessage; reply: SimMessage }>(`/api/whatsapp/threads/${pid}/messages`, {
      body,
    }),
  patientHome: (pid: string) => req<PatientHome>(`/api/patient/${pid}/home`),
  callStaff: (pid: string) =>
    post<{ ticket_id: string; within_minutes: number }>(`/api/patient/${pid}/call-staff`, {}),
  requestOtp: (phone: string) =>
    post<{ otp_id: string; demo_code: string; expires_in_s: number }>("/api/otp/request", {
      phone,
    }),
};
