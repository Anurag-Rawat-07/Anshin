# Architecture

> This describes the build as of 12 December 2026. Speech is already Sarvam (task A-01). [`plan.md`](../plan.md) changes three more parts: LiveKit to LiveKit Cloud (A-02), WhatsApp to Meta's Cloud API with calls through LiveKit's WhatsApp connector (B-03 to B-05, A-03), and hosting to one AWS server (B-01, B-02). Each task updates its section here when it lands.
>
> **LiveKit Cloud (A-02):** when `LIVEKIT_URL` is a `wss://` Cloud URL, the browser, the staff call room and the agent all use that one project; the api passes the URL to the browser in the token response. The local dev container stays for laptops without Cloud keys.
>
> The README's "Architecture" section is the same text for judges. Change both together.

## The three rules

| Rule | Where it lives |
|---|---|
| **The LLM only proposes.** It produces reply text and `ToolProposal`s, never side effects. | `anshin_core/llm/*`, `models.ToolProposal` |
| **Code decides.** The journey state machine says which tools are allowed now. Guards check every proposal. A refusal returns a *reason* to the LLM, so it asks a question instead of guessing. | `anshin_core/journey/*`, `anshin_core/tools/guards.py`, `tools/registry.run_tool` |
| **People confirm.** HIGH urgency stops the agent and hands over to the duty nurse. Only staff can take a journey out of `ESCALATED`. | `safety/scorer.py`, `handoff/*`, `/dashboard/nurse` |

## One engine behind every channel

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

## Streaming voice pipeline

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

### Latency budget

The deck's target is **~1.1 s**, with a hard ceiling of **1.5 s** on 95% of turns, measured from the end of the caller's speech to the first audio of the reply. Real turns can be slower than that; the dashboard shows the measured numbers next to the budget rather than hiding the gap. Levers: shorter reply sentences and a faster first TTS sentence. Measured on 12 December 2026 with Sarvam and the demo script: STT 0.31–0.39 s, first audio 0.6–0.8 s after the reply text, 1.7–1.9 s per turn in all (the local Whisper build took 3.2–7.4 s). `tracing/StageTimer` records five stages per turn and publishes a `stage.timing` event: `end_of_turn → transcript → safety → llm_first_sentence → filter_first_audio`. The dashboard plots them at `/dashboard/latency`.

- **Barge-in** stops speech immediately. Only the words that were actually spoken are kept (`turn.reply.interrupted = true`).
- **A tool slower than 700 ms** triggers a holding line ("Checking the doctor's timings").

### Speech (Sarvam)

Speech is [Sarvam](https://docs.sarvam.ai), behind the `STTProvider` / `TTSProvider` interfaces in `anshin_core/speech/` (task A-01, DECISIONS #35). It needs `SARVAM_API_KEY`; without it a call connects, the UI shows "Key not set: SARVAM", and Anshin cannot hear or speak. The local Whisper + SYSPIN service it replaced is kept at the git tag `whisper-local`.

| Step | Sarvam API | Notes |
|---|---|---|
| Speech to text | `POST /speech-to-text`, model `saaras:v4` (`SARVAM_STT_MODEL`), mode `transcribe` (`SARVAM_STT_MODE`) | `sarvam_stt.py`. One request per utterance, sent as a 16 kHz WAV (at most the last 30 s). `language_code` is `kn-IN` / `hi-IN` / `en-IN` once the call's language is locked, `unknown` (detect) before that. A timeout (`SARVAM_STT_TIMEOUT_MS`, 4 s) or any error goes to the keypad, then a callback; there is no second STT model. |
| Text to speech | `POST /text-to-speech`, model `bulbul:v3` (`SARVAM_TTS_MODEL`), one voice for all three languages (`SARVAM_TTS_SPEAKER`, default `ishita`) | `sarvam_tts.py`. One request per sentence, 16 kHz WAV, `enable_preprocessing` on (numbers and English words). The calm voice for MEDIUM urgency uses `pace` 0.85. Audio goes out in 100 ms chunks, so a barge-in stops it at once. |

LiveKit's Silero VAD decides where a turn ends, and the agent sends that utterance to speech-to-text. Each reply sentence goes to text-to-speech as soon as the output filter passes it, and the next sentence is synthesised while the current one plays. **Live captions while the caller speaks are off by default** (`STT_PARTIAL_INTERVAL_MS=0`), because each partial is a paid request; the final caption of every turn still shows. `2500` turns them on (one partial every 2.5 s).

**The caller's language is chosen once per call.** After the greeting, Anshin offers a keypad menu ("1 ಕನ್ನಡ, 2 हिंदी, 3 English", each spoken in its own language). A key press, or else the language detected on the first utterance, locks it; from then on speech-to-text gets that fixed language every turn (never re-detected), and prompts and TTS use it. It is kept on the journey (`JourneySnapshot.lang`, `journey.lang`) and in Redis for the live call.

Accuracy and speed are measured with `make stt-eval` on `data/eval_audio/{kn,hi,en}` (CER/WER, seconds per clip, and whether safety keywords still fire). On 12 December 2026, `saaras:v4` scored CER 2.5% (kn), 0.0% (hi) and 1.5% (en) at about 0.3 s per clip, with every safety keyword found; the old Kannada Whisper scored 5.3%. Results: `evals/results/stt-sarvam-2026-12-12.md`.

The agent never crashes on a missing key. It always joins the room; without `SARVAM_API_KEY` it tells the browser "Key not set: SARVAM" (data topic `agent_status`) and waits until speech is ready; and without an LLM key it still transcribes the caller and runs the safety check, then says that its key isn't set.

## The LLM talks, the state machine decides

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

## Safety beside every turn

Urgency is the highest signal seen so far, and it **never goes down during a call**. The signals are:

- per-language keyword rules (`data/safety/keywords.*.yaml`), always on and run in-process
- a multilingual-e5-small classifier (DECISIONS #29), run on each sentence
- emotion2vec voice distress on 3 s windows (`ENABLE_EMOTION2VEC`)
- an explicit request for a human (saying "human", or pressing 0)

| Urgency | Action |
|---|---|
| LOW | continue |
| MEDIUM | slower, calmer voice, offer a person |
| HIGH | stop mid-sentence, pause bookings (`ESCALATED`), transfer to the duty nurse with a summary; code rings the nurse, the backup, then opens an urgent callback, until a person is in the call (`handoff/ladder.py`) |

The **output filter** blocks diagnoses and medicine doses. Every fact must come from an approved hospital document (RAG over pgvector). If no source exists, Anshin says "I don't know, a person will call you" and opens a callback ticket.

## One record across channels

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

## Integrations follow real standards, as mocks

| Mock | Shape | Swap by |
|---|---|---|
| `/mock/fhir` | FHIR R4 `Patient`, `Practitioner`, `Schedule`, `Slot`, `Appointment`, `DiagnosticReport` (status only, never a result), searchset Bundles, conditional create (`If-None-Exist`) | `FHIR_BASE_URL` |
| `/mock/abha` | ABDM sandbox v3 profile login (OTP → token → profile); client: `anshin_core/identity/abha.py` | `ABHA_BASE_URL` + an `AbhaGateway` for ABDM's session token and encrypted login id |
| `/mock/queue`, `/mock/billing`, `/mock/insurance`, `/mock/paging`, `/mock/sms` | documented in `/docs` | base URLs in `config.py` |

## When a service fails, the call keeps going

| Service | Detected by | What Anshin does | Demo toggle |
|---|---|---|---|
| Speech to text | No transcript within `SARVAM_STT_TIMEOUT_MS` (4 s), or a Sarvam error | Offer the keypad ("Press 1 if Friday at 11 works"), then a callback | `stt` |
| LLM | No first token within 1.2 s → holding line, keep waiting; error or nothing by 6 s (DECISIONS #27) | Short holding line, one retry, then create a callback | `llm` |
| Booking (FHIR) | Fails twice in a row | Keep details, create callback, **never confirm** ("The front desk will call you back within the hour") | `booking` |
| WhatsApp | Message not delivered | Send the same update by SMS (mock) | `whatsapp` |
| Safety classifier | Down or too slow | Keyword rules alone, with a lower bar to escalate (MEDIUM keyword → HIGH) | `safety_classifier` |

The decisions live in `resilience/fallbacks.py` as pure functions and are unit-tested. Every outbound call has a timeout (`resilience/timeouts.py`). Bookings carry idempotency keys. Outgoing messages go through the `outbox` table. The `/dev` page flips Redis flags (`anshin:chaos:<flag>`), which `resilience/chaos.py` reads. The FHIR mock already returns 503 when `booking` is on.
