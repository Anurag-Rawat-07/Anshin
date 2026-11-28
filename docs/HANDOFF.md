# Handoff to Jiten (2026-11-29)

Anurag worked in your folders while you were away (J1.1 and J1.2 were reassigned to him in `docs/PLAN.md`). This note lists every change there, what is ready for you to build on, and how the WhatsApp simulator should talk to the engine. Shapes are in `docs/CONTRACTS.md`; this note only points at them.

Status in `PLAN.md`: B0.1 (both agreed), A0.1, A1.1, A1.2, A1.3, J1.1 and J1.2 are ticked. A1.4 (prompts) is built and waiting for a Kannada read-through.

## 1. What changed in your folders

### `services/api/app/mocks/` (J1.1, merged in PR #1)
- `fhir.py`:
  - every error is a FHIR `OperationOutcome` (404 not-found, 400 invalid, 409 conflict, 503 transient); a bad `start=` date used to crash with a 500;
  - new search params: `Patient?telecom=<phone>` (last 10 digits) and `Appointment?status=`;
  - booking an unknown patient or slot is a 400;
  - `PATCH /Appointment/{id}` only accepts `{"status": "cancelled"}`.
- `abha.py`:
  - OTP transactions and tokens live in Redis with expiries (10 / 30 min); an OTP transaction is single-use;
  - new `POST /v3/link/carecontext` (ABDM v3 shape; 403 for someone else's ABHA, 409 if the patient already holds a different ABHA);
  - new `GET /v3/link/carecontext`, a mock-only helper that lists the links.
- `queue.py`, `billing.py`, `sms.py`, `paging.py`, `insurance.py`: descriptions only, so every endpoint is documented in `/docs`.
- Check: `make mock-smoke` (54 curl checks; it cancels its test booking and resets the booking toggle, but leaves one SMS and one page in the mock logs).

### `services/api/app/db/` (J1.2)
- No schema change for J1.2: the nine tables were already complete. `make migrate-check` proves it on a throwaway database:
  - upgrade, then `alembic check`;
  - `hospital_id` NOT NULL everywhere;
  - the append-only trigger works;
  - downgrade with data present, then upgrade again.
- Earlier, before git: `journey.lang` (migration `0002_journey_language.py`), plus `lang` in `seed.py`, in `data/seed/demo_journeys.json` and in the `journeys` / `dashboard` routers. This is the caller's language, fixed once per call.

### Other api files
| File | Change | Where |
|---|---|---|
| `app/events_store.py`, `app/ws/hub.py` | `call.started` / `call.ended` create and close `call` rows (`apply_call_event`), so `/api/dashboard/calls` and `/api/calls/live` fill | PR #1 |
| `app/routers/whatsapp_sim.py` | optional `lang` on the send body (PR #1); **now runs the real engine** (this PR, see section 3) | PR #1 + this PR |
| `app/engine_store.py` (new) | `SqlEngineStore`: the engine's database access on your models (DECISIONS #25) | this PR |
| `scripts/` (new) | `mock_smoke.sh`, `migration_check.sh`, `chat.py`, `engine_e2e.{sh,py}` | PR #1 + this PR |

### `apps/web/lib/` (B0.1, before git)
`types.ts` gained:
- `EventPayloads`, `isEvent(e, "urgency.changed")` and `SafetySignal`;
- the LiveKit data messages: `DtmfMessage`, `CaptionMessage`, `AgentStatusMessage`;
- `LivekitTokenResponse` (moved there from `api.ts`);
- `CallDetail.journey.lang` and `SpeechStatus.whisper_model_kn`.

The dashboard pages still cast payloads by hand. Switching them to `isEvent` is your call.

## 2. Ready for you to wire up

| Your task | What the engine already gives you |
|---|---|
| **J1.3** API + WS hub | Done in practice: simulator messages go through `orchestrator.handle_turn` and get a reply, and the engine's events are broadcast on `/ws/dashboard`. Check it and tick it if you agree. |
| **J1.4** simulator UI | The endpoints in section 3. Replies can contain line breaks (one slot option per line): render with `white-space: pre-wrap`. A reply takes 1–5 s with tools, so show a typing indicator. |
| **J1.5** dashboard | Live call rows from `call.*` events; `tool.*`, `journey.state_changed`, `urgency.changed` and `escalation.created` events with typed payloads (`EventPayloads`). |
| **J4.2** outbox dispatcher + SMS fallback | `send_confirmation` writes `outbox` rows with `status="pending"`: `template`, `body`, `patient_id`, unique `idempotency_key`. The rest is yours (`events/outbox.py` has the plan): <ul><li>deliver pending rows (`FOR UPDATE SKIP LOCKED`);</li><li>insert a `sim_message` with `outbox_id`, which makes the confirmation card appear in the thread;</li><li>publish `whatsapp.message` + `outbox.sent`;</li><li>with chaos `whatsapp` on or a failed delivery: an SMS row with `fallback_of`.</li></ul> Templates: `booking_confirmed`, `prep_instructions` (text from the approved doc), `token_update`, `reschedule_link`, `callback_created`. |
| **J3.1** nurse queue | `escalation` rows (`status="open"`) with `summary` = `HandoffSummary`: `patient_label` (masked), `caller_relation`, `lang`, `urgency`, `reason`, `what_was_happening`, `last_utterances`. Created by safety (chest pain etc.) or by the `escalate` tool. Existing endpoints: `GET /api/dashboard/nurse-queue`, `POST /api/dashboard/escalations/{id}/accept`. |
| **J4.3** callback tickets | `callback_ticket` rows from `create_callback`, from two booking failures in a row ("never confirm"), from an LLM that failed twice, and from replies blocked by the output filter. Existing endpoint: `GET /api/dashboard/callbacks`. |
| **J0.1** seed | Still 4 patients; the plan asks for 6. The engine identifies callers by the hashed `channel_identity` rows the seed writes, so new patients need `identities` (phone and/or WhatsApp). |

Open items in your code:
- `events_store.persist_event`: `TODO(jiten)` retry on `IntegrityError` (two writers on one journey).
- A `call` row stays `live` if the agent dies mid-call; a sweep for stale rows would fix it.

## 3. How the WhatsApp simulator talks to the engine

**REST** (CONTRACTS.md, "REST: journeys, calls, channels"):

| Method | Path | Use |
|---|---|---|
| GET | `/api/whatsapp/threads` | thread list (masked name / phone, last message) |
| GET | `/api/whatsapp/threads/{patient_id}` | messages of one thread (`SimMessage[]`) |
| POST | `/api/whatsapp/threads/{patient_id}/messages` | body `{body, lang?}` → `{inbound, reply}`. Runs one engine turn. `lang` (`kn`\|`hi`\|`en`) defaults to the patient's preferred language. |

How a thread behaves:
- **Caller:** the thread's own number identifies the caller (hashed lookup), so Ravi's thread is Ravi, who may book for his mother.
- **Session:** a Redis session (`anshin:session:wa:<hospital>:<patient_id>`, 30 idle minutes) keeps verification, history and a pending OTP between messages. After it expires, the caller verifies again (verification is per session, never from the past).
- **Before verification:** the journey is provisional, so events carry `journey_id: null` and are broadcast but not stored. Once `verify_caller` succeeds, the patient's open journey is continued, or a new one is created, and every later event carries its id.
- **Never empty:** the reply is always a non-empty message. Without an LLM key it reads "Key not set: GEMINI_API_KEY…"; safety (chest pain → nurse) still runs.
- **OTP:** for unknown numbers it is sent through `POST /mock/sms/send`. Show `/mock/sms/messages` somewhere so the demo can read it.

**WebSocket** `/ws/dashboard` (CONTRACTS.md, "WebSocket"). Events from a simulator turn have `channel: "whatsapp"`:

| Event | When |
|---|---|
| `whatsapp.message` | the inbound message and the reply (`direction` in/out, masked `thread`) |
| `tool.proposed` / `tool.result` | every tool the model proposes, with `ok`, `ms`, `reason` (why code refused) |
| `journey.state_changed` | e.g. `OFFER_AND_BOOK → CONFIRM_WHATSAPP` after a booking |
| `urgency.changed`, `escalation.created` | safety, or the `escalate` tool |
| `outbox.sent` | once your J4.2 dispatcher delivers |

**Try it:**
- `make chat ARGS="--phone 9886012233 --lang kn"`: the same endpoint from the terminal, printing these events.
- `make engine-e2e E2E_LANG=kn`: a full booking on a throwaway database with the real LLM (needs `GEMINI_API_KEY`).
- Note: Lakshmi's seeded journey is ESCALATED, so bookings for her are paused on the demo data.
