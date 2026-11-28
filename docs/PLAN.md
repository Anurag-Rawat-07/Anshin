# Anshin prototype: build plan

Scope: technical deck pages 1–10 only. Everything after that is in `docs/FUTURE_SCOPE.md`.
Owners: **[anurag]** handles the engine, agent, safety and failure handling. **[jiten]** handles the web app, API, mocks, data and the live dashboard. **[both]** tasks are done together.
Rule: tick a box only when its **Done when** check passes and `/verify` still passes, meaning the stack boots with no `.env` and `localhost:3000` loads.
Tasks are numbered: `A` for Anurag, `J` for Jiten, `B` for both. "Needs" lists the tasks that block this one.

---

## Phase 0: Agree and unblock (do this first, together)

- [x] **B0.1 [both] Freeze contracts v1.** Review `docs/CONTRACTS.md`: REST endpoints and WebSocket events (`call.*`, `turn.*`, `tool.*`, `journey.state_changed`, `urgency.changed`, `escalation.created`, `stage.timing`, `whatsapp.message`, `outbox.sent`).
  Done when: both agree, and `models.py` and `types.ts` match.
- [ ] **J0.1 [jiten] Seed data.** One hospital, 4 doctors with OPD hours (Medicine OPD Dr. 10:00–13:00), 7 days of slots, 6 patients. Include **Lakshmi (64, Kannada, high BP)** with her son linked as `family_link.can_book=true`. Add approved docs (prep instructions, OPD timings, visiting rules) in en/kn/hi.
  Done when: seeding is idempotent and `/mock/fhir/Slot` returns free slots.
- [ ] **J0.2 [jiten] Event replayer (dev only).** Replays `demo_journeys.json` over `/ws/dashboard`, so the UI can be built before the engine is ready.
  Done when: the dashboard updates live from replayed events.
- [x] **A0.1 [anurag] LLM adapter.** Gemini through its OpenAI-compatible endpoint, with streaming and tool calling, and a `KeyNotSet` result when the key is missing.
  Done when: a script streams a reply with the key set and returns "Key not set" without it.

## Phase 1: Text channel end-to-end (WhatsApp simulator)

**Engine (Anurag)**
- [x] **A1.1 State machine + guards.** States are VERIFY_CALLER → COLLECT_DETAILS → OFFER_AND_BOOK → CONFIRM_WHATSAPP → REMIND_RESCHEDULE → QUEUE_VISIT_DAY → FOLLOW_UP, with ESCALATED reachable from any state. Five checks run before any commit: caller verified, slot free, caller may book for this patient, idempotency key, state allows the tool. A failed check sends its reason back to the LLM.
  Done when: unit tests cover every check passing and failing.
- [ ] **A1.2 Tools.** `verify_caller` (OTP via the mock), `lookup_patient`, `check_slots`, `book_slot`, `reschedule`, `send_confirmation` (writes to the outbox), `queue_status`, `create_callback`, `escalate`. Needs: A1.1, J1.1.
  Done when: each tool works against the mocks in a test.
- [ ] **A1.3 Orchestrator `handle_turn`.** Resolve the hashed identity to a patient or family link, then load the open journey. Build the prompt for the current state and language, stream the LLM reply, run any proposed tools through the guards, commit, append a `journey_event` and emit WebSocket events and stage timings. Needs: A0.1, A1.2, J1.2.
  Done when: a scripted text conversation books a slot.
- [ ] **A1.4 Prompts.** System and per-state prompts in kn/hi/en. The reply language stays fixed to the caller's language, and mixed Kannada-English input is handled.
  Done when: the Kannada booking conversation reads naturally.

**Web and API (Jiten)**
- [ ] **J1.1 [anurag] (reassigned) Mocks.** FHIR R4 Patient, Practitioner, Schedule, Slot and Appointment, returning a conflict on a double booking. ABHA (OTP + link, ABDM sandbox shapes), queue/token, billing, SMS and paging. All appear in `/docs`.
  Done when: every mock is documented and works with curl.
- [ ] **J1.2 [anurag] (reassigned) Database and migrations.** Tables: `patient`, `channel_identity`, `family_link`, `journey`, `journey_event` (append-only), `audit_log`, `outbox`, `turn_timing`, `callback_ticket`. Every row has `hospital_id`.
  Done when: Alembic upgrade and downgrade both run cleanly.
- [ ] **J1.3 API + WebSocket hub.** WhatsApp simulator send and receive go to `handle_turn`, and the WebSocket hub broadcasts to dashboards. Needs: A1.3 (stub until then).
  Done when: a message sent from the simulator gets a reply.
- [ ] **J1.4 WhatsApp simulator UI.** Chat window, confirmation card ("Appointment confirmed · Thu 10:30 · Medicine OPD"), prep instructions, token card and a one-tap reschedule. Kannada renders correctly.
- [ ] **J1.5 Dashboard.** Stats (calls today, bookings, sent to a nurse) and a live calls list. Call detail shows the journey stepper, the masked patient and caller, the reason, urgency, the tool log with timings in ms, and the transcript. **Reveal (logged)** writes to `audit_log`.

🎯 **Milestone M1:** The son books Amma's BP check-up in Kannada through the WhatsApp simulator. The booking appears live on the dashboard and the confirmation card arrives.

## Phase 2: Voice pipeline

- [ ] **J2.1 [jiten] Browser call page.** LiveKit token endpoint, `/call` page with mic, a speaking indicator, live captions, end call, and an on-screen keypad that sends key presses as data messages. Shows "Voice models loading…" until `/status` reports `services.speech.status` = `ready`, and "Key not set" only for the LLM key.
- [x] **A2.0 [anurag] Speech service (local, no keys).** A `services/speech` FastAPI service. `/stt` uses **faster-whisper** (int8 on CPU, model from `WHISPER_MODEL`, default `small`, language hint kn/hi/en). `/tts` uses **MMS-TTS** (`facebook/mms-tts-kan`, `-hin`, `-eng`), with `speaking_rate` for the calmer medium-urgency voice. **Indic Parler-TTS** sits behind `TTS_ENGINE=indic_parler`. Models download on first start into a Docker volume, and `/health` reports `loading` until they're ready.
  Done when: a Kannada WAV is transcribed, and Kannada text comes back as audio.
- [ ] **A2.1 [anurag] Agent worker.** Joins the room. LiveKit voice activity detection finds the end of each turn, and the utterance goes to `/stt`. Partial transcripts come from re-transcribing about every 1 s while the caller speaks. Each reply sentence goes to `/tts` as soon as it's ready. Needs: A2.0, J2.1 for testing.
  Done when: you hear a reply in Kannada.
- [ ] **A2.2 [anurag] Voice uses the same orchestrator.** A journey started on a call continues in WhatsApp without asking anything twice. Needs: A1.3.
- [ ] **A2.3 [anurag] Barge-in + holding line.** Speech stops when the caller talks over it, and unspoken words are removed from the record. Any tool slower than 700 ms triggers a holding line ("Checking the doctor's timings").
- [ ] **A2.4 [anurag] Stage timings.** Record per turn: end of turn, final transcript, safety check, first LLM sentence, filter and first audio. Local CPU speech won't reach the deck's 1.1 s target, so show the measured numbers honestly next to the budget. Tune by trying `WHISPER_MODEL=base` and shorter TTS sentences.
- [x] **J2.2 [jiten] Latency page.** Per-stage bars against the 1.5 s budget, plus p95 across turns.

🎯 **Milestone M2:** A browser call in Kannada books a slot, the WhatsApp simulator shows the confirmation, and the latency page shows the call's turns.

## Phase 3: Safety check and escalation

- [x] **A3.1 [anurag] Keyword rules** for kn/hi/en (chest pain, breathlessness and so on), plus a request for a human (saying "human" or pressing 0).
- [ ] **A3.2 [anurag] Safety service.** An IndicBERT classifier with a small head trained on about 300 labelled seed sentences across the 3 languages. emotion2vec sits behind `ENABLE_EMOTION2VEC`.
  Done when: `/classify` returns an urgency level, and reports "unavailable" if there are no weights.
- [ ] **A3.3 [anurag] Urgency scorer and actions.** Urgency takes the highest signal and never goes down. Medium means a slower, calmer voice and an offer of a person. High means cut speech mid-sentence, pause bookings (`book_slot` shows "paused: escalated") and create an escalation with a summary.
- [ ] **A3.4 [anurag] Output filter + RAG.** Ingest the approved docs into pgvector and block diagnoses and doses. If there's no source: "I don't know, a person will call you" and a ticket is opened.
- [ ] **J3.1 [jiten] Nurse queue page.** Escalations show the summary, reason, urgency and transcript. **Join call** puts the nurse into the LiveKit room, and the escalation can be marked resolved.
- [ ] **J3.2 [jiten] Alerts.** Urgency badges, plus a toast and sound on the dashboard when an escalation arrives.

🎯 **Milestone M3:** Mid-booking, the caller says "ಅಮ್ಮನಿಗೆ ಬೆಳಿಗ್ಗೆಯಿಂದ ಎದೆ ನೋವು" ("Amma has had chest pain since morning"). Speech stops, booking is paused, the nurse page shows the summary and the nurse joins the call.

## Phase 4: When a service fails, the call keeps going

- [x] **J4.1 [jiten] `/dev` failure toggles + chaos API.** Redis flags for speech to text, the LLM, booking, WhatsApp and the safety classifier, plus the key status panel.
- [ ] **A4.1 [anurag] Speech-to-text failure.** No transcript in time (`STT_TIMEOUT_MS`, default 800 ms on top of the measured Whisper baseline) → retry with the fallback model `WHISPER_FALLBACK_MODEL=tiny` → keypad prompt ("Press 1 if Friday at 11 works").
- [ ] **A4.2 [anurag] LLM failure.** No first words within 1.2 s → holding line → one retry → create a callback.
- [ ] **A4.3 [anurag] Booking failure.** Fails twice → keep the details, create a callback and never confirm ("The front desk will call you back within the hour").
- [ ] **A4.4 [anurag] Classifier failure.** Classifier down → keyword rules alone, with a lower bar to escalate.
- [ ] **J4.2 [jiten] Outbox dispatcher + SMS fallback.** An undelivered WhatsApp message is resent by SMS (mock), with no duplicates. The dashboard shows an "SMS fallback" badge.
- [ ] **J4.3 [jiten] Callback tickets list** on the dashboard.

🎯 **Milestone M4:** Each of the 5 toggles is shown live with the expected caller-facing behaviour.

## Phase 5: Demo polish

- [ ] **J5.1 [jiten] Patient mobile view.** Token ("Now serving 9 · 5 ahead · Leave home by 9:50"), my medicines, reschedule and call staff, in kn/hi/en.
- [ ] **A5.1 [anurag] Remaining journey states.** REMIND_RESCHEDULE: a reminder the night before with prep instructions. QUEUE_VISIT_DAY: token updates. FOLLOW_UP: visit notes become medicine reminders in Kannada through the WhatsApp simulator.
- [ ] **B5.1 [both] Rehearse `docs/DEMO_SCRIPT.md` end-to-end** three times, then record a backup video.
- [ ] **B5.2 [both] Release check.** On a fresh clone: `docker compose up --build` with no `.env` → `localhost:3000` works. Make the repo public and add README screenshots.

---

### Order of work (who can run in parallel)

| Step | Anurag | Jiten |
|---|---|---|
| 1 | B0.1 → A0.1 → A1.1 | B0.1 → J0.1 → J0.2 → J1.2 → J1.1 |
| 2 | A1.2 → A1.3 → A1.4 | J1.5 → J1.4 → J1.3 (wire up once A1.3 lands) |
| 3 | A2.0 → A2.1 → A2.2 → A2.3 → A2.4 | J2.1 → J2.2 → J4.1 |
| 4 | A3.1 → A3.3 → A3.4 → A3.2 | J3.1 → J3.2 → J4.2 → J4.3 |
| 5 | A4.1–A4.4 → A5.1 | J5.1 → help Anurag with the demo seed and the WhatsApp templates |
| 6 | B5.1, B5.2 | B5.1, B5.2 |

Merge points where you must sync: **B0.1** (contracts), **J1.3 ↔ A1.3** (text channel), **J2.1 ↔ A2.1** (voice), **J3.1 ↔ A3.3** (escalation), **J4.1 ↔ A4.x** (toggles).
