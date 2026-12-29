# Contracts

This file is the source of truth for both developers. It is mirrored in `packages/anshin_core/anshin_core/models.py` (Pydantic) and `apps/web/lib/types.ts` (TypeScript). Change all three in the same PR.

Base URL from the browser: `http://localhost:8000`. All times are ISO-8601 with a timezone. All IDs are strings.

## REST: status

| Method | Path | Response |
|---|---|---|
| GET | `/health` | `{"ok": true}` |
| GET | `/status` | see below |

```json
{
  "keys": {
    "LLM":      {"name": "LLM", "set": false, "env": ["GEMINI_API_KEY"], "feature": "Agent replies and tool proposals", "fallback": "Calls still connect: Anshin transcribes the caller and says its key is not set"},
    "WHATSAPP": {"name": "WHATSAPP", "set": false, "env": ["WHATSAPP_TOKEN", "WHATSAPP_PHONE_NUMBER_ID"], "feature": "...", "fallback": "..."},
    "SARVAM":   {"name": "SARVAM", "set": true, "env": ["SARVAM_API_KEY"], "feature": "Voice calls: speech-to-text and text-to-speech (Sarvam)", "fallback": "Calls connect, but Anshin cannot hear or speak. ..."},
    "PII":      {"name": "PII", "set": true, "env": ["PII_KEY"], "feature": "Encryption of patient data in the database", "fallback": "Everything works, but patient data is stored as plain text"}
  },
  "services": {"api": "ok", "postgres": "ok", "redis": "ok", "safety": "ok", "livekit": "ok",
               "speech": {"status": "ready", "models": {"stt": "saaras:v4", "tts": "bulbul:v3"}},
               "agent": {"status": "demo_script", "mode": "demo_script", "missing_keys": ["LLM"], "ts": 1764340000.0},
               "rag": {"status": "ready", "chunks": 24}},
  "chaos": {"stt": false, "llm": false, "booking": false, "whatsapp": false, "safety_classifier": false},
  "llm": {"provider": "gemini", "model": "gemini-3.5-flash-lite", "demo_script": true},
  "hospital_id": "hsp_blr_demo"
}
```

## REST: dashboard (`/api/dashboard`)

| Method | Path | Response |
|---|---|---|
| GET | `/stats` | `{calls_today, live_calls, bookings_today, sent_to_nurse_today, open_escalations, open_callbacks, urgent_cases, median_time_to_person_s, dropped_handoffs, p50_turn_ms, p95_turn_ms, budget_ms, window_hours}`. `dropped_handoffs`: urgent cases past their time with no person and no callback; must be 0 |
| GET | `/calls?limit=50` | `CallSummary[]`: `{id, journey_id, channel, lang, status: "live"\|"ended", outcome, started_at, duration_s, caller_relation, patient_masked, state, urgency}` |
| GET | `/calls/{call_id}` | `CallDetail`: `{call, journey: {id, state, urgency, version, summary, lang}, patient (masked), transcript[], tools[], events[], timings[], escalation}` |
| GET | `/nurse-queue` | `Escalation[]` (open first). `journey_id` is null for a caller who was not identified. The ladder (B-07): `ringing`, `ringing_since`, `ladder_step` (0 not rung, 1 nurse, 2 backup, 3 callback open), `rung_to: [{to: "duty_nurse"\|"backup_nurse", first_at, last_at, times}]`, `joined_at`, `call_live`, `phone_masked`, `callback: {id, status, due_at}\|null`. `summary.said_while_waiting[]`: what the caller said after the handoff. `verdict: "emergency"\|"worry"\|"misuse"\|null`: what the alarm was, said by the person who closed the case. `earlier_alarms: {times, emergency, worry, misuse}\|null`: calls to the nurse from the same number in the 30 days before (null: number not known); only information, it changes nothing about the case |
| POST | `/escalations/{id}/accept` | body `{staff}` → `Escalation` (writes `audit_log`). Gives the nurse `HANDOFF_GRACE_S` to join a live call; it does not stop the ringing. 409 if the case is closed |
| POST | `/escalations/{id}/join` | body `{staff}` → `StaffJoinResponse` `{token, room, identity: "staff-…", url}` for the live call's LiveKit room (`url` as in `/api/livekit/token`); marks the escalation accepted, writes `audit_log`. 409 if the call has ended. The agent stops speaking and stays silent once a `staff-` participant joins |
| POST | `/escalations/{id}/resolve` | body `{staff, resume: "previous"\|"close", verdict?: "emergency"\|"worry"\|"misuse", note?}` → `Escalation & {result}`. `verdict` is optional here; the nurse page asks for it when it closes a nurse case. Status `closed`. `previous`: the journey leaves `ESCALATED` (actor `staff`) to the state it was escalated from, urgency back to `LOW`; `close`: the journey ends (`is_active=false`), the next contact starts a new one. Publishes `journey.state_changed` / `urgency.changed`, writes `audit_log`. Stops the ladder. Closes the urgent callback only if a person was in the call. Without a journey, `resume` changes nothing |
| GET | `/callbacks` | `CallbackTicket[]`: `{id, journey_id, call_id, escalation_id, patient_id, patient_masked, phone_masked, lang, reason, details, status, due_at, created_at}`, open first, urgent cases on top, then the soonest `due_at`. `patient_*` and `lang` are null when the caller was never identified; `phone_masked` is then the number they called from. `escalation_id`: the urgent case, one ticket per case |
| POST | `/callbacks/{id}/close` | body `{staff}` → `{id, status: "closed"}`. Staff have called back: the number is removed from the ticket, an urgent case counts as accepted, writes `audit_log` |
| GET | `/outbox?limit=20` | `OutboxItem[]`: `{id, journey_id, channel: "whatsapp"\|"sms", template, status: "pending"\|"sent"\|"delivered"\|"read"\|"failed", fallback_of, attempts, last_error, patient_masked, created_at, sent_at}`, newest first. An SMS with `fallback_of` replaced the WhatsApp row it names (the dashboard's "SMS fallback" badge) |
| GET | `/demo-codes?call_id=` | `DemoCode[]`: `{id, code, to_last4, call_id, expires_at}`: the verification codes that the SMS mock "sent" and that still work, the newest per number. Demo only: the list is empty with a real SMS provider. `call_id` is null for a code of a chat |
| GET | `/latency?limit=200` | `{target_ms, budget_ms, p50_ms, p95_ms, within_budget_pct, turns: StageTimings[]}` |

`CallDetail.transcript[]`: `{seq, ts, speaker: "caller"|"agent", text, translation_en?, interrupted, sources[]}`
`CallDetail.tools[]`: `{tool_call_id, tool, args, ok, ms, reason, result, holding_line_played}`

## REST: journeys, calls, channels

| Method | Path | Notes |
|---|---|---|
| GET | `/api/journeys` | list: `{id, patient_id, state, urgency, version, lang, summary, updated_at}` |
| GET | `/api/journeys/{id}` | same + `calls[]`. `lang` (`kn`\|`hi`\|`en`\|null) is the caller's language, fixed once per call |
| GET | `/api/journeys/{id}/events?after_seq=0` | `journey_event` rows |
| GET | `/api/calls/live` | live calls |
| POST | `/api/calls/events` | body `Event` → persisted + broadcast (agent fallback to Redis pub/sub) |
| POST | `/api/calls/{id}/start`, `/api/calls/{id}/end` | stub, not called yet (the agent publishes `call.*` events through Redis) |
| POST | `/api/livekit/token` | body `{lang, display_name, caller_patient_id?}` (demo caller ID: the call comes "from" that seeded patient's phone; omitted = unknown number) → `{token, room, identity, url, voice: "loading"\|"ready"\|"down", agent_ready, missing_keys}` (`url` is the `wss://` LiveKit Cloud URL when `LIVEKIT_URL` is one, so the web app needs no rebuild; with the local dev server it is `null` and the browser uses `NEXT_PUBLIC_LIVEKIT_URL`) |
| GET | `/api/whatsapp/threads` | `{thread_id, patient_id, name_masked, phone_masked, lang, messages, last}`. One per patient, plus one per number that wrote to us and is not on record: there `patient_id` and `name_masked` are `null` and `thread_id` is the number's own id (`ci_…`), otherwise `thread_id` = `patient_id` |
| GET | `/api/whatsapp/threads/{thread_id}` | `SimMessage[]`: `{id, channel: "whatsapp"\|"sms", direction: "in"\|"out", body, status, created_at, template}`. `template` is the outbox template (`booking_confirmed`, `prep_instructions`, `token_update`, `reschedule_link`, `callback_created`, `visit_reminder`, `visit_notes`, `medicine_reminder`, `seed`) for delivered updates, `null` for chat replies; the simulator renders it as a card |
| POST | `/api/whatsapp/messages` | body `{phone, body, lang?}` → `{thread_id, inbound, reply}`, for any number, on record or not (422 if `phone` does not have 10 to 15 digits). Runs `orchestrator.handle_turn` through `run_whatsapp_turn`; the session is kept per hashed number. `lang` (`kn`\|`hi`\|`en`) defaults to the session's, then the patient's preferred one, then the script of the message. When the number is linked to a patient, its messages move to the patient's thread and `thread_id` changes. `make chat` uses this endpoint |
| POST | `/api/whatsapp/threads/{patient_id}/messages` | body `{body, lang?}` → the same, written from the number of a patient on record. 409 if that patient has no phone number |
| POST | `/api/translate` | body `{texts: string[]}` (max 200) → `{items: [{text, en, source}]}`. English view for the demo (the simulator's "Show in English" switch); patients always get messages in their own language. `source`: `same` (already English), `known` (Anshin's own template, line, approved document or seeded message, translated back exactly), `llm` (LLM key set), or null with `en: null` (no key and not Anshin's own text) |
| GET/POST | `/webhooks/whatsapp` | real Meta Cloud API: verify, messages, statuses and calls. See "WhatsApp messages" and "WhatsApp calls" below |
| GET | `/api/patient/{patient_id}/home` | `{patient, journey, appointment, queue: {token, now_serving, ahead, leave_by}, medicines, can_reschedule, paused}`. `appointment` is the next booked one (rest of today counts); `queue` only on the visit day; `can_reschedule` = the journey state allows the `reschedule` tool; `paused` = the journey is `ESCALATED` |
| GET | `/api/patient/{patient_id}/slots` | `{appointment_id, slots: [{id, start}]}`: free slots with the same doctor for the next 7 days (FHIR mock), soonest first. 404 without an upcoming appointment, 503 if FHIR is down |
| POST | `/api/patient/{patient_id}/reschedule` | body `{appointment_id, slot_id, lang?}` → `{ok, error, appointment, confirmation_queued}`. Runs the engine's `reschedule` tool through the guards, then `send_confirmation` (`booking_confirmed`, outbox). `error` ∈ `paused` (escalated), `not_now` (state does not allow it), `slot_taken`, `callback` (booking failed twice: callback ticket opened, never confirm), `unavailable` |
| POST | `/api/patient/{patient_id}/call-staff` | body `{lang?}` (optional) → `{ticket_id, within_minutes}`. The engine's `create_callback` tool |
| POST | `/api/otp/request` | body `{phone, purpose}` → `{otp_id, demo_code, expires_in_s}` (demo shows the code) |
| POST | `/api/otp/verify` | body `{otp_id, code}` → `{verified}` |
| POST | `/api/dev/replay` | dev only. Body `{speed?}` (default 4) → `{started, events, duration_s}`. Re-broadcasts the seeded `demo_journeys.json` events on `/ws/dashboard` with fresh `ts` and no `seq`; nothing is stored |
| POST | `/api/dev/journey-step` | dev only (A5.1). Body `{patient_id, step: "night_before"\|"visit_day"\|"medicine_reminders", time?: "morning"\|"afternoon"\|"night"}` → `{patient_id, journey_id, state, messages: [{outbox_id, channel, queued, body}]}`, or `{patient_id, journey_id, error}` when the journey is not ready for the step (e.g. `ESCALATED`, no appointment, no visit notes). Runs the step the api's clock runs (`JOURNEY_SCHEDULER_ENABLED`, IST: 19:00 reminder + prep for tomorrow, 08:00 visit day → `QUEUE_VISIT_DAY` + token, 08/13/20:00 medicine reminders) for one patient now. `queued: false` = that update was already sent; a token is sent again only when the queue moved. 404 = no active journey |
| POST | `/api/dashboard/journeys/{journey_id}/visit-notes` | A5.1. Body `{doctor, medicines: [{name, instructions, times: ["morning"\|"afternoon"\|"night"], days}], note?, staff?}` → `{journey_id, state: "FOLLOW_UP", messages}`. Moves the journey to `FOLLOW_UP` (through `QUEUE_VISIT_DAY`), publishes `visit.notes`, sends the notes summary on WhatsApp in the patient's language, and replaces the patient app's medicine list. Reminders follow at each time. 409 if the journey cannot take notes (e.g. `ESCALATED`: staff resolve it first) |
| GET | `/api/chaos` | `{flags: {flag: bool}, info: {flag: text}}` |
| PUT | `/api/chaos/{flag}` | body `{enabled}`; flags: `stt`, `llm`, `booking`, `whatsapp`, `safety_classifier` |
| POST | `/api/audit/reveal` | body `{patient_id, field: "name"\|"phone"\|"dob"\|"abha_number", staff, reason}`, or `escalation_id` / `callback_id` with `field: "phone"` (the number to call) → `{value, logged: true}` |
| GET | `/api/audit` | recent audit rows |
| GET | `/api/clinic` | who Anshin works for now → `ClinicNow`: `{name, uploaded, doctors: [{name, department, free_this_week}]}`. `uploaded` is false for the demo hospital |
| GET | `/api/clinic/example.xlsx` | an example sheet to fill in |
| POST | `/api/clinic/preview?filename=` | the body is the file itself (`.xlsx` or `.csv`, up to 1 MB) → `ClinicPreview`: `{clinic_name, doctors: ClinicDoctor[], problems: [{row, text}]}`. Nothing is saved. A row that is not clear is a problem, never a guess. 413 too large, 422 not readable (`detail` says why) |
| POST | `/api/clinic` | body `ClinicSetup`: `{clinic_name, doctors: ClinicDoctor[], staff?}`, what a person confirmed → `ClinicNow`. Anshin then offers only these doctors, with slots for 14 days. 422 with the reason. Writes `audit_log` |
| POST | `/api/clinic/reset` | body `{staff?}` → `ClinicNow`: the demo hospital again. Booked visits stay. Writes `audit_log` |

`ClinicDoctor`: `{name, department, hours: [{days: 0..6 (0 = Monday), start: "HH:MM", end: "HH:MM"}], minutes, languages, qualification, by_reason, slots_per_week}`. `by_reason` is false for a department that `visit_reason.py` does not know: Anshin offers it only when the caller names it. The setup endpoints have no login, like the other staff pages of the demo.

Patient app (demo): the patient picked on screen counts as signed in (verified). Its actions are tool proposals from the caller on channel `app`; `tool.proposed`, `tool.result` and `journey.state_changed` are published like any channel's.

Mocks are documented in `/docs` under `/mock/*`.

Two engine tools read them for a question at any point of a call or chat (C-06). `report_status` → `{reports: [{test, status: "ready"\|"not ready"}], instruction}`: never what a report says, and a refused caller is not told whether one exists. `bill_estimate` → `{service, amount_inr, estimate: true}`. Both show up as `tool.proposed` and `tool.result` events; no event shape changed.

## WebSocket: `/ws/dashboard`

Server → client only. Every message uses this envelope:

```json
{
  "type": "turn.transcript",
  "ts": "2026-11-28T09:12:03.120Z",
  "hospital_id": "hsp_blr_demo",
  "journey_id": "jrn_lakshmi",
  "call_id": "call_lakshmi_chest",
  "seq": 27,
  "channel": "voice",
  "actor": "caller",
  "payload": { }
}
```

- When a client connects, it receives a `system.heartbeat` with `{hello: true}`, then the last 30 events with `"replay": true`.
- A `system.heartbeat` follows every 5 s.
- Producers publish the envelope (JSON) on the Redis channel **`anshin:events`** (`anshin_core.events.journey_events.publish`). The api persists events that have a `journey_id` as `journey_event` rows, assigns `seq`, and fans them out.
- `call.started` creates the `call` row (status `live`, id = `call_id`) and `call.ended` closes it (`status`, `outcome`, `ended_at`, `duration_s`; computed from `started_at` when the payload sends `0`). This is what fills `/api/dashboard/calls` and `/api/calls/live`. Repeats are idempotent.

| type | payload |
|---|---|
| `system.heartbeat` | `{"clients": 2}` every 5 s; `{"hello": true}` on connect |
| `call.started` | `{"channel": "voice", "lang": "kn", "room": "anshin-call-1a2b", "caller_masked": "R••• M••••• (son)"}` |
| `call.ended` | `{"duration_s": 146, "outcome": "booked"}`; outcome ∈ booked, escalated, callback, info, abandoned, rescheduled |
| `turn.transcript` | `{"turn": 2, "text": "ನಾಳೆ morning ಆದರೆ ಒಳ್ಳೆಯದು.", "lang": "kn", "final": true, "translation_en": "Tomorrow morning would be good."}` |
| `turn.reply` | `{"turn": 2, "text": "ನಿಮ್ಮ ಟೋಕನ್ ಬರಲು ಸುಮಾರು", "interrupted": true, "sources": ["kn/opd_timings"], "translation_en": "..."}`; `text` is only what was actually spoken |
| `tool.proposed` | `{"tool_call_id": "t4", "tool": "book_slot", "args": {"patient_id": "pat_lakshmi", "slot_id": "slot_prac_rao_20261129_1100"}}`. In `args`, `name`, `dob`, `value`, `phone` and `abha_number` are masked (`"S•••• R••••"`, `"••••"`, `"••••0001"`) |
| `tool.result` | `{"tool_call_id": "t4", "tool": "book_slot", "ok": false, "ms": 2000, "result": null, "reason": "That slot was just taken. Call check_slots again...", "holding_line_played": true}` |
| `journey.state_changed` | `{"from": "OFFER_AND_BOOK", "to": "CONFIRM_WHATSAPP", "version": 4, "actor": "system", "reason": "book_slot succeeded"}` |
| `urgency.changed` | `{"from": "LOW", "to": "HIGH", "reason": "chest pain", "signals": [{"source": "keyword", "urgency": "HIGH", "detail": "ಎದೆ ನೋವು", "lang": "kn"}]}` |
| `escalation.created` | `{"escalation_id": "esc_lakshmi", "urgency": "HIGH", "target": "duty_nurse", "summary": "64 F, Kannada. Chest pain since morning..."}` |
| `escalation.updated` | `{"escalation_id": "esc_1", "action": "ringing", "ringing": ["duty_nurse"], "ladder_step": 1, "urgency": "HIGH", "target": "duty_nurse", "callback_id": null, "summary": "..."}`. The handoff ladder (B-07). `action` ∈ ringing, callback (it opened, and people are rung again), accepted, waiting, joined, words (the caller said something), stopped, closed. `ringing` = who was rung just now. Only first rings, the callback and the join are in the journey log |
| `stage.timing` | `{"turn": 3, "end_of_turn_ms": 220, "transcript_ms": 280, "safety_ms": 25, "llm_first_sentence_ms": 610, "filter_first_audio_ms": 150, "total_ms": 1285, "budget_ms": 1500}` |
| `whatsapp.message` | `{"direction": "out", "thread": "••••5567", "body": "✅ ...", "status": "delivered"}` |
| `outbox.sent` | `{"outbox_id": "obx_2", "channel": "sms", "status": "sent", "fallback_of": "obx_1"}`. A WhatsApp row that is not delivered (failure toggle `whatsapp`) publishes `status: "failed"` and is never retried on WhatsApp; its one SMS row (`fallback_of` = that row) follows within about a second. A real message also publishes `delivered` and `read` when Meta reports them; those two, and every chat reply, are live only (`journey_id` null, not in the journey log) |
| `visit.notes` | `{"doctor": "Dr. Ananya Rao", "medicines": [{"name": "Amlodipine 5 mg", "instructions": "After breakfast", "times": ["morning"], "days": 30}], "note": "", "start": "2026-12-02", "staff": "Dr. Ananya Rao"}`. Staff saved the visit notes (A5.1): the journey is now `FOLLOW_UP`, and each medicine becomes a WhatsApp reminder at its times (08:00 morning, 13:00 afternoon, 20:00 night IST) for its days, in the patient's language. Names and instructions are copied as typed |

Enums:

- `JourneyState`: `VERIFY_CALLER`, `COLLECT_DETAILS`, `OFFER_AND_BOOK`, `CONFIRM_WHATSAPP`, `REMIND_RESCHEDULE`, `QUEUE_VISIT_DAY`, `FOLLOW_UP`, `ESCALATED`
- `Urgency`: `LOW`, `MEDIUM`, `HIGH`
- `Channel`: `voice`, `whatsapp`, `app`, `dashboard`, `sms`
- `Actor`: `caller`, `agent`, `system`, `staff`

`services.rag.status` is `loading` until the local embedding model (multilingual-e5-small, no key) has downloaded and the approved documents are in pgvector, then `ready` (`down` if that failed; answers then say a person will call back). `services.speech.status` is `ready` when `SARVAM_API_KEY` is set (with `models.stt` / `models.tts`, the Sarvam models) and `down` with `"models": {}` when it is not; `keys.SARVAM` then shows "Key not set: SARVAM". `loading` is kept in the type but Sarvam never sends it. `services.agent.mode` is `ready` (LLM key set), `demo_script` (no LLM key, `DEMO_SCRIPT=true`: the rule-based demo script answers, through the same guards and tools), `listen_only` (no LLM key and `DEMO_SCRIPT=false`: captions and safety only), or `error`. `llm.demo_script` is true when replies on every channel come from the demo script (no key, `DEMO_SCRIPT=true`).

## Speech (Sarvam, outbound only)

The agent calls Sarvam directly (header `api-subscription-key: $SARVAM_API_KEY`, base `SARVAM_BASE_URL`, default `https://api.sarvam.ai`) through `anshin_core.speech.SarvamSTT` / `SarvamTTS`. There is no speech service of our own (the old one is at the git tag `whisper-local`).

| Method | Path | Request | Response |
|---|---|---|---|
| POST | `/speech-to-text` | multipart: `file` (16 kHz mono WAV, at most the last 30 s of the utterance), `model` = `SARVAM_STT_MODEL` (`saaras:v4`), `mode` = `SARVAM_STT_MODE` (`transcribe`), `language_code` = `kn-IN`\|`hi-IN`\|`en-IN`, or `unknown` until the call's language is locked | `{"request_id": "...", "transcript": "ಎದೆ ನೋವು ಇದೆ", "language_code": "kn-IN", "language_probability": 0.98}` (`language_probability` only when detecting) |
| POST | `/text-to-speech` | JSON `{"text": "...", "language_code": "kn-IN", "model": "bulbul:v3", "speaker": "ishita", "pace": 1.0, "speech_sample_rate": 16000, "output_audio_codec": "wav", "enable_preprocessing": true}`; `pace` 0.85 = calm voice; `text` at most 2,500 characters | `{"request_id": "...", "audios": ["<base64 WAV>", ...]}`; the items are decoded and joined |

Errors are `{"error": {"message", "code", "request_id"}}` with HTTP 400/403/422/429/500/503. Any error or a timeout (`SARVAM_STT_TIMEOUT_MS`, `TTS_TIMEOUT_MS`) becomes `StageTimeout("stt"|"tts")`: STT then goes to the keypad, and a failed TTS sentence is skipped (logged). Without a key the clients raise `SpeechNotReady` and send nothing.

## WhatsApp messages (Meta ↔ api)

Used when `WHATSAPP_TOKEN` and `WHATSAPP_PHONE_NUMBER_ID` are set. The webhook rules are in the next section.

**In:** each `value.messages[]` goes to `on_message(message)` (`services/api/app/whatsapp_receive.py`), once per message id and in order per sender. Text and button presses run `run_whatsapp_turn`. A voice note, photo or file gets the fixed line `whatsapp_text_only`. The reply language is the script of the message, or English if it is clearly English, else as for `/api/whatsapp/messages`. Without `from` (the sender hides the number) the `from_user_id` is the sender.

**Out:** the reply is an outbox row with template `chat_reply`. `/api/dashboard/outbox` does not list it, and in a thread its `template` is `null`; its `status` starts at `queued`. The dispatcher sends every WhatsApp row to `POST /{phone_number_id}/messages` with `biz_opaque_callback_data` = the outbox id. **Patients with a made-up number from `data/seed` stay in the simulator**, unless `DEMO_PHONE_MAP` gives them a real one.

**Delivery:** each `value.statuses[]` moves the row `sent` → `delivered` → `read`, never back. `failed`, or a refusal by Meta, gives exactly one SMS. Temporary faults are tried 3 times.

## WhatsApp calls (Meta → api → LiveKit)

`GET /webhooks/whatsapp`: Meta's handshake; the challenge is returned only for `hub.mode=subscribe` and our `WHATSAPP_VERIFY_TOKEN`, else 403. `POST /webhooks/whatsapp`: 200 `{"received": true}` at once, the work follows in the background; 401 wrong or missing `X-Hub-Signature-256`; 400 not JSON; 413 over 3 MB; 503 `WHATSAPP_APP_SECRET` is not set.

Each item of `value.calls[]` (webhook field `calls`) goes to `on_call_event(call, contacts)` in `services/api/app/whatsapp_calls.py`, which tells LiveKit Cloud's WhatsApp connector to accept or end the call. LiveKit carries the audio.

The caller joins room `anshin-wa-<hash>` as `caller-wa-<hash>` with metadata `{"channel": "whatsapp", "lang": "kn", "caller_hash"?, "caller_masked"?}`. It is a voice call to the agent and the dashboard (`call.started.channel` stays `voice`), but there is no keypad: no language menu, and if speech recognition fails twice the caller gets a callback instead of a keypad prompt.

## Agent ↔ browser (LiveKit)

Mirrored as `DATA_TOPICS` in `models.py` and `DtmfMessage` / `CaptionMessage` / `AgentStatusMessage` / `HandoffMessage` in `types.ts`.


- Room name: `anshin-call-<hex>`. The participant metadata is `{"lang": "kn", "caller_hash"?: "<HMAC of the phone number>", "caller_masked"?: "R•••• M•••• ••••2233"}`. Caller ID arrives only as the hash (like `channel_identity.value_hash`), never the raw number; the agent resolves it like a WhatsApp number (A2.2). The number itself is only in Redis, `anshin:caller-number:<room>`, for two hours: for a callback, and so that a new caller is registered with the phone they call from.
- Internal (not in `/docs`): the agent reaches the database through the api, `POST /internal/engine/{method}` (the `EngineStore` methods, `anshin_core.store_http`) and `POST /internal/engine/persist_events` (events from before the call knew its journey).
- Keypad: data packets on topic **`dtmf`** with payload `{"digit": "1", "language"?: true}`. `0` means "a person, please". While a code from an SMS is awaited, the digits are collected (six of them are one caller turn, `*` starts again) and choose no language; a `0` before any other digit still asks for a person, because no code starts with 0; `language: true` marks a press of the page's language buttons, which always switches the language.
- Captions (agent → browser): topic **`captions`**, `{"speaker": "caller"|"agent", "text": "...", "final": false}`. Partials arrive about every second while the caller speaks.
- Agent status (agent → browser): topic **`agent_status`**, `{"voice": "loading"|"ready"|"down", "llm": true, "lang": "kn"|"hi"|"en"|null, "lang_locked": false, "message": "Voice models loading…"|null}`.
- Handoff (api → browser and agent, sent by the server, so without a sender): topic **`handoff`**, `{"state": "ringing_nurse"|"ringing_backup"|"late"|"joined"|"closed"}`, at each ring of an urgent case. `late` = the urgent callback is open and both are still being rung. During the first three, the agent tells a quiet caller every 10 seconds that it is still with them; `joined` and `closed` end that.
- Language choice: the agent speaks a menu after the greeting ("1 ಕನ್ನಡ, 2 हिंदी, 3 English"). Keypad `1`/`2`/`3` choose it at any point in the call (except while a keypad prompt is open, when `1`/`2` answer it); with no key press, the first utterance's detected language is used. It is never re-detected: only a key press changes it, and `agent_status` then reports the new `lang`. It is stored on the journey (`journey.lang`).
- Agent heartbeat: Redis key `anshin:agent:heartbeat` = `{"ts", "mode": "ready"|"demo_script"|"listen_only"|"error", "missing_keys"}`.
