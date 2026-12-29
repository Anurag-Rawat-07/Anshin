# Anshin

**Anshin** is a multilingual (Kannada, Hindi, English) AI voice receptionist for Indian hospitals and clinics. Patients call in (in this demo, from the browser over WebRTC) or message on WhatsApp (in this demo, a simulated inbox). Anshin checks who they are, registers and books them, and confirms on WhatsApp. Anything clinical goes to a duty nurse. Hospital staff can watch every call live on a dashboard.

> **Round 2 work is in progress (December 2026).** [`plan.md`](plan.md) lists what changes next: Sarvam speech (done: task A-01), LiveKit Cloud, Meta's WhatsApp Cloud API (messages and calls), the patient app as a PWA, and an AWS deployment. Until each task lands, this README describes the current build.

Three rules run through the whole system:

1. **The LLM only proposes.** It suggests replies and tool calls.
2. **Code decides.** The journey state machine and the tool guards approve or refuse each proposal.
3. **People confirm.** The duty nurse or the front desk takes over anything clinical or uncertain.

## Screenshots

These were taken on a fresh `docker compose up --build` with no `.env` (seeded demo data), except the WhatsApp follow-ups.

| | |
|---|---|
| ![Dashboard](screenshots/dashboard.png) **Dashboard**: live calls, callbacks, messages to patients, live events. With no keys, a banner says which key is missing. | ![Call detail](screenshots/call-detail.png) **Call detail**: the journey stepper, a Kannada/English transcript with translation, and the tool log (the LLM proposes, code decides). |
| ![Nurse queue](screenshots/nurse-queue.png) **Duty nurse queue**: chest pain stopped the call. The nurse can join the live call, accept, or resolve. | ![Patient app](screenshots/patient-app.png) **Patient app** (kn/hi/en): token, visit, medicines, reschedule, call staff. |
| ![WhatsApp follow-ups](screenshots/whatsapp-followups.png) **WhatsApp simulator**: after the visit, the visit-day token, the doctor's notes and a medicine reminder in Kannada. | ![Failure toggles](screenshots/dev-failures.png) **/dev**: each failure toggle and what Anshin does when that service fails; follow-up steps can also be run on demand. |

## Run it (one command, no `.env`)

```bash
docker compose up --build
```

Then open **http://localhost:3000**. The dashboard loads with seeded demo journeys.

| URL | What |
|---|---|
| http://localhost:3000 | Staff dashboard (redirects to `/dashboard`) |
| http://localhost:3000/call | "Call the hospital": browser WebRTC call + on-screen keypad |
| http://localhost:3000/whatsapp | Simulated WhatsApp inbox |
| http://localhost:3000/patient | Patient mobile app (token, visit, medicines, reschedule, call me back; kn/hi/en). Works with no API key |
| http://localhost:3000/setup | Clinic setup: upload an Excel or CSV list of doctors, check it, and Anshin books with them |
| http://localhost:3000/dev | Failure toggles + key status |
| http://localhost:8000/docs | API + every mock (`/mock/fhir`, `/mock/abha`, ...) |
| http://localhost:8000/status | Keys set / not set, service health |
| ws://localhost:8000/ws/dashboard | Live events |
| ws://localhost:7880 | LiveKit (dev mode, key `devkey` / `secret`) |

Ports used: `3000` web, `8000` api, `7880` + `7881/tcp` + `50000-50100/udp` LiveKit. The safety, Postgres and Redis services are internal only.

**LiveKit Cloud (calls from anywhere).** Put `LIVEKIT_URL` (`wss://<project>.livekit.cloud`), `LIVEKIT_API_KEY` and `LIVEKIT_API_SECRET` in `.env` and run `docker compose up --build`. The api then gives the browser the Cloud URL, and `/status` shows LiveKit `ok` when the key works. Without these, calls use the local dev container above.

### Voice

Calls hear and speak through [Sarvam](https://docs.sarvam.ai) (Saaras speech-to-text, Bulbul text-to-speech), so a voice call needs `SARVAM_API_KEY` (dashboard.sarvam.ai → API Keys). Without it a browser call connects, but Anshin cannot hear or speak; the WhatsApp simulator, the dashboard and the patient app work as before. Details: [Speech (Sarvam)](#speech-sarvam).

### Behaviour when a key is missing

The app starts and shows its main screen **without any secret keys**. Features that need a key show a **"Key not set: NAME"** banner, and the header shows whether the LLM is connected or the demo script is answering. No service exits because a key is missing:

| Key | Without it |
|---|---|
| `LLM` (`GEMINI_API_KEY`, or `OPENAI_COMPATIBLE_*`) | The demo script answers instead (`DEMO_SCRIPT=true`): calls and WhatsApp can book, move a visit, give a token or the OPD timings, through the same guards. With `DEMO_SCRIPT=false` the agent only listens and WhatsApp replies say "Key not set". |
| `WHATSAPP` (`WHATSAPP_TOKEN` + `WHATSAPP_PHONE_NUMBER_ID`) | The simulated inbox at `/whatsapp` is used instead. |
| `SARVAM` (`SARVAM_API_KEY`) | Calls connect, but Anshin cannot hear or speak. Everything else works. |
| `PII` (`PII_KEY`) | Everything works, but patient data is stored as plain text. Make a key with `openssl rand -hex 32` and keep a copy: without it nobody can read the data again. |

### How to add a key

```bash
cp .env.example .env        # never commit .env (it is gitignored)
# edit .env, e.g. GEMINI_API_KEY=...
docker compose up -d        # recreates the containers whose env changed
```

To switch the LLM to Groq or OpenAI, change config only: set `LLM_PROVIDER=openai_compatible`, `OPENAI_COMPATIBLE_BASE_URL`, `OPENAI_COMPATIBLE_API_KEY` and `LLM_MODEL`.

### Make targets

```
make up      # build + start in the background
make down    # stop (keeps the DB volume)
make clean   # stop and drop the DB volume (fresh seed next start)
make logs    # follow logs
make seed    # re-run the idempotent seed
make test    # anshin_core unit tests in a clean Python 3.11 container
make lint    # ruff + black --check, eslint + prettier --check
make call-lab  # simulated patients call Anshin in batches, on a page of its own: http://localhost:4000
make stt-eval  # Sarvam speech-to-text CER/WER + seconds per clip on data/eval_audio (stack up)
```

## Architecture

> Same text as [docs/ARCHITECTURE.md](docs/ARCHITECTURE.md). Change both together. [`plan.md`](plan.md) lists the parts that Round 2 changes.

### The three rules

| Rule | Where it lives |
|---|---|
| **The LLM only proposes.** It produces reply text and `ToolProposal`s, never side effects. | `anshin_core/llm/*`, `models.ToolProposal` |
| **Code decides.** The journey state machine says which tools are allowed now. Guards check every proposal. A refusal returns a *reason* to the LLM, so it asks a question instead of guessing. | `anshin_core/journey/*`, `anshin_core/tools/guards.py`, `tools/registry.run_tool` |
| **People confirm.** HIGH urgency stops the agent and hands over to the duty nurse. Only staff can take a journey out of `ESCALATED`. | `safety/scorer.py`, `handoff/*`, `/dashboard/nurse` |

### One engine behind every channel

```mermaid
flowchart LR
  subgraph Channels
    P[Phone<br/>browser WebRTC via LiveKit]
    W[WhatsApp<br/>simulated inbox / Cloud API]
    A[Patient app<br/>mobile web view]
    D[Staff dashboard]
  end
  P --> AG[agent service<br/>LiveKit Agents worker]
  W --> API[api service<br/>FastAPI]
  A --> API
  D <-->|REST + /ws/dashboard| API
  AG --> CORE
  API --> CORE
  subgraph CORE[anshin_core: one engine]
    O[orchestrator.handle_turn] --> SM[journey state machine]
    O --> T[tools + guards]
    O --> S[safety scorer + output filter]
    O --> R[RAG over approved docs]
    O --> L[LLM adapter]
  end
  T --> M[(mock FHIR / ABHA / queue / SMS / paging)]
  S --> SF[safety service<br/>e5 classifier, emotion2vec flagged]
  AG --> SP[Sarvam speech API<br/>Saaras STT + Bulbul TTS]
  CORE --> PG[(Postgres + pgvector)]
  CORE --> RD[(Redis: live call state,<br/>chaos flags, events)]
  RD -->|pub/sub anshin:events| API
```

Every channel calls the same `orchestrator.handle_turn(ctx, turn)`. A journey belongs to a **patient**, not a channel. That is how WhatsApp picks up exactly where the call stopped.

### Streaming voice pipeline

```mermaid
sequenceDiagram
  participant C as Caller
  participant LK as LiveKit room (VAD, turn-taking, barge-in)
  participant STT as STT (Sarvam Saaras)
  participant SAF as Safety (keywords + e5 classifier)
  participant LLM as LLM agent
  participant SM as State machine + tool guards
  participant F as Output filter
  participant TTS as TTS (Sarvam Bulbul)
  C->>LK: speech (kn/hi/en, code-mixed)
  LK->>STT: audio frames
  Note over LK: end_of_turn mark (VAD silence)
  LK-->>STT: while speaking, if turned on: growing buffer (live captions)
  STT-->>SAF: final transcript (within the STT timeout)
  par alongside every turn
    SAF-->>SM: urgency (only rises)
  and
    STT->>LLM: transcript + state prompt + RAG passages
    LLM-->>SM: tool proposal
    SM-->>LLM: result or reason
    LLM-->>F: sentence 1 (streamed)
  end
  F-->>TTS: allowed sentence
  TTS-->>C: first audio (speak each sentence as soon as it is ready)
  C-->>LK: barge-in → stop TTS, drop unspoken words
```

#### Latency budget

The deck's target is **~1.1 s**, with a hard ceiling of **1.5 s** on 95% of turns, measured from the end of the caller's speech to the first audio of the reply. Real turns can be slower than that; the dashboard shows the measured numbers next to the budget rather than hiding the gap. Levers: shorter reply sentences and a faster first TTS sentence. Measured on 12 December 2026 with Sarvam and the demo script: STT 0.31–0.39 s, first audio 0.6–0.8 s after the reply text, 1.7–1.9 s per turn in all (the local Whisper build took 3.2–7.4 s). `tracing/StageTimer` records five stages per turn and publishes a `stage.timing` event: `end_of_turn → transcript → safety → llm_first_sentence → filter_first_audio`. The dashboard plots them at `/dashboard/latency`.

- **Barge-in** stops speech immediately. Only the words that were actually spoken are kept (`turn.reply.interrupted = true`).
- **A tool slower than 700 ms** triggers a holding line ("Checking the doctor's timings").

#### Speech (Sarvam)

Speech is [Sarvam](https://docs.sarvam.ai), behind the `STTProvider` / `TTSProvider` interfaces in `anshin_core/speech/` (task A-01, DECISIONS #35). It needs `SARVAM_API_KEY`; without it a call connects, the UI shows "Key not set: SARVAM", and Anshin cannot hear or speak. The local Whisper + SYSPIN service it replaced is kept at the git tag `whisper-local`.

| Step | Sarvam API | Notes |
|---|---|---|
| Speech to text | `POST /speech-to-text`, model `saaras:v4` (`SARVAM_STT_MODEL`), mode `transcribe` (`SARVAM_STT_MODE`) | `sarvam_stt.py`. One request per utterance, sent as a 16 kHz WAV (at most the last 30 s). `language_code` is `kn-IN` / `hi-IN` / `en-IN` once the call's language is locked, `unknown` (detect) before that. A timeout (`SARVAM_STT_TIMEOUT_MS`, 4 s) or any error goes to the keypad, then a callback; there is no second STT model. |
| Text to speech | `POST /text-to-speech`, model `bulbul:v3` (`SARVAM_TTS_MODEL`), one voice for all three languages (`SARVAM_TTS_SPEAKER`, default `ishita`) | `sarvam_tts.py`. One request per sentence, 16 kHz WAV, `enable_preprocessing` on (numbers and English words). The calm voice for MEDIUM urgency uses `pace` 0.85. Audio goes out in 100 ms chunks, so a barge-in stops it at once. |

LiveKit's Silero VAD decides where a turn ends, and the agent sends that utterance to speech-to-text. Each reply sentence goes to text-to-speech as soon as the output filter passes it, and the next sentence is synthesised while the current one plays. **Live captions while the caller speaks are off by default** (`STT_PARTIAL_INTERVAL_MS=0`), because each partial is a paid request; the final caption of every turn still shows. `2500` turns them on (one partial every 2.5 s).

**The caller's language is chosen once per call.** After the greeting, Anshin offers a keypad menu ("1 ಕನ್ನಡ, 2 हिंदी, 3 English", each spoken in its own language). A key press, or else the language detected on the first utterance, locks it; from then on speech-to-text gets that fixed language every turn (never re-detected), and prompts and TTS use it. It is kept on the journey (`JourneySnapshot.lang`, `journey.lang`) and in Redis for the live call.

Accuracy and speed are measured with `make stt-eval` on `data/eval_audio/{kn,hi,en}` (CER/WER, seconds per clip, and whether safety keywords still fire). On 12 December 2026, `saaras:v4` scored CER 2.5% (kn), 0.0% (hi) and 1.5% (en) at about 0.3 s per clip, with every safety keyword found; the old Kannada Whisper scored 5.3%. Results: `evals/results/stt-sarvam-2026-12-12.md`.

The agent never crashes on a missing key. It always joins the room; without `SARVAM_API_KEY` it tells the browser "Key not set: SARVAM" (data topic `agent_status`) and waits until speech is ready; and without an LLM key it still transcribes the caller and runs the safety check, then says that its key isn't set.

### The LLM talks, the state machine decides

```
VERIFY_CALLER → COLLECT_DETAILS → OFFER_AND_BOOK → CONFIRM_WHATSAPP → REMIND_RESCHEDULE → QUEUE_VISIT_DAY → FOLLOW_UP
                                   ESCALATED reachable from every state; leaving it needs Actor.STAFF
```

Each journey has one patient and one state at a time. The tables in `journey/transitions.py` define:

- `ALLOWED_TOOLS`: which tools each state allows. The LLM is only shown those tools. `escalate` and `create_callback` are always allowed. In `ESCALATED`, only `create_callback` is allowed.
- `TRANSITIONS` and `TOOL_ADVANCES`: a successful tool result moves the journey forward.

`book_slot(patient, slot)` must pass these checks (`guards.guard_book_slot`):

1. the current state allows it
2. the caller was verified **in this call**
3. the caller may book for this patient (`family_link.can_book`)
4. it is not a repeat (idempotency key; a repeat returns the earlier result)
5. the slot is still free in FHIR

### Safety beside every turn

Urgency is the highest signal seen so far, and it **never goes down during a call**. The signals are:

- per-language keyword rules (`data/safety/keywords.*.yaml`), always on and run in-process
- a multilingual-e5-small classifier, run on each sentence
- emotion2vec voice distress on 3 s windows (`ENABLE_EMOTION2VEC`)
- an explicit request for a human (saying "human", or pressing 0)

| Urgency | Action |
|---|---|
| LOW | continue |
| MEDIUM | slower, calmer voice, offer a person |
| HIGH | stop mid-sentence, pause bookings (`ESCALATED`), transfer to the duty nurse with a summary |

The **output filter** blocks diagnoses and medicine doses. Every fact must come from an approved hospital document (RAG over pgvector). If no source exists, Anshin says "I don't know, a person will call you" and opens a callback ticket.

### One record across channels

| Table | Notes |
|---|---|
| `patient` | encrypted with `PII_KEY`, searched by keyed hashes, masked in the UI, "Reveal (logged)" writes to `audit_log` |
| `channel_identity` | hashed phone / WhatsApp / app login / ABHA (the hash needs `PII_KEY`), `verified_at` |
| `family_link` | `can_book`, `reports_consent` |
| `journey` | `state`, `urgency`, `version` (optimistic locking); one *active* journey per patient |
| `journey_event` | append-only (DB trigger): `seq`, `channel`, `actor`, `type`, `payload` |
| `audit_log` | append-only (DB trigger), simple rows |
| `outbox` | every outgoing WhatsApp/SMS; unique idempotency key |
| `call`, `turn_timing`, `escalation`, `callback_ticket` | dashboard |
| `doc_chunk` | RAG chunks + `vector(384)` |
| `mock_*` | back the FHIR/queue mocks |

Every row has `hospital_id`. Redis holds live call state, OTPs, chaos flags and the `anshin:events` pub/sub channel.

### Integrations follow real standards, as mocks

| Mock | Shape | Swap by |
|---|---|---|
| `/mock/fhir` | FHIR R4 `Patient`, `Practitioner`, `Schedule`, `Slot`, `Appointment`, `DiagnosticReport` (status only, never a result), searchset Bundles, conditional create (`If-None-Exist`) | `FHIR_BASE_URL` |
| `/mock/abha` | ABDM sandbox v3 profile login (OTP → token → profile); client: `anshin_core/identity/abha.py` | `ABHA_BASE_URL` + an `AbhaGateway` for ABDM's session token and encrypted login id |
| `/mock/queue`, `/mock/billing`, `/mock/insurance`, `/mock/paging`, `/mock/sms` | documented at http://localhost:8000/docs | base URLs in `config.py` |

### When a service fails, the call keeps going

| Service | Detected by | What Anshin does | Demo toggle |
|---|---|---|---|
| Speech to text | No transcript within `SARVAM_STT_TIMEOUT_MS` (4 s), or a Sarvam error | Offer the keypad ("Press 1 if Friday at 11 works"), then a callback | `stt` |
| LLM | No first token within 1.2 s → holding line, keep waiting; error or nothing by 6 s | Short holding line, one retry, then create a callback | `llm` |
| Booking (FHIR) | Fails twice in a row | Keep details, create callback, **never confirm** ("The front desk will call you back within the hour") | `booking` |
| WhatsApp | Message not delivered | Send the same update by SMS (mock) | `whatsapp` |
| Safety classifier | Down or too slow | Keyword rules alone, with a lower bar to escalate (MEDIUM keyword → HIGH) | `safety_classifier` |

The decisions live in `resilience/fallbacks.py` as pure functions and are unit-tested. Every outbound call has a timeout (`resilience/timeouts.py`). Bookings carry idempotency keys. Outgoing messages go through the `outbox` table. The `/dev` page flips Redis flags (`anshin:chaos:<flag>`), which `resilience/chaos.py` reads. The FHIR mock already returns 503 when `booking` is on.

## Repository layout

```
docker-compose.yml   one command: postgres, redis, livekit, api, safety, agent, web
packages/anshin_core shared Python engine (state machine, tools, safety, adapters)   Role C (speech/: Role A)
services/api         FastAPI gateway: dashboard APIs, channels, WS hub, mocks       Role B
services/agent       LiveKit Agents worker: the streaming voice pipeline             Role A
services/safety      e5 classifier / emotion2vec (flagged) safety service           Role A
apps/web             Next.js 14 dashboard, call page, WhatsApp sim, patient view      Role B (patient app, PWA: Role C)
data/                seed data, approved hospital docs, safety keywords (read-only)
call-lab/            the call lab: 60 scenarios and 16 calls with sound, in batches   Role C (its own stack)
docs/                architecture, contracts, decisions, future scope
plan.md, tasks/      the Round 2 plan and one file per task
screenshots/         README screenshots
```
