# packages/anshin_core (Role C; `speech/` is Role A)

The shared engine, installed into the api, agent and safety images. Every channel calls `orchestrator.handle_turn`.

## Rules the code must enforce

- **The LLM never commits actions.** It yields text and `ToolProposal`s only. Everything with a side effect goes through `tools/registry.run_tool`.
- **Every tool goes through guards** (`tools/guards.py`), cheap checks first:
  1. the current state allows the tool (`journey/transitions.ALLOWED_TOOLS`);
  2. the caller was verified *in this call*;
  3. the caller may book for this patient (self, or `family_link.can_book`);
  4. the idempotency key is new (a repeat returns the earlier result, never runs twice);
  5. the caller heard this time in an earlier turn (`ctx.slots_heard`): the LLM may not look for times and take one in the same turn;
  6. the slot is still free in FHIR.
  A failed check returns a `reason` that goes back to the LLM so it asks instead of guessing. `run_tool` never raises.
- **Urgency only rises** within a call (`safety/scorer.py`, `journey.machine.raise_urgency`). HIGH → `ESCALATED`, bookings paused. Only `Actor.STAFF` leaves `ESCALATED`.
- **The LLM is silent while a journey is `ESCALATED`.** `handle_turn` answers with the fixed lines in `prompts/holding_lines.yaml` (`waiting_*`, picked by `handoff/waiting.py`). They never promise a time.
- **Every external call has a timeout from `config.py`**:
  - STT: one Sarvam request, `SARVAM_STT_TIMEOUT_MS` (4 s); a timeout or an error → the keypad, then a callback;
  - LLM first token: 1.2 s → holding line, keep waiting; an error or nothing by `LLM_HARD_TIMEOUT_MS` (6 s) → one retry, then a callback (DECISIONS #27);
  - a tool slower than 700 ms gets a holding line;
  - booking fails twice in a row → keep the details, create a callback, **never confirm**;
  - safety classifier down → keyword rules alone, with a lower bar.
  The decisions live in `resilience/fallbacks.py` as pure functions. Keep them pure and tested.
- **Spoken or sent facts need a RAG source** (approved docs in pgvector). With no source, say "I don't know, a person will call you" and open a ticket. `safety/output_filter.py` blocks diagnoses and doses.
- **Reports and prices (C-06):** `report_status` gives only "ready" or "not ready", to the patient or with `family_link.reports_consent`; code says the refusal, and nobody learns whether a report exists. `bill_estimate` lets code say the price. The output filter blocks what a report says and any price that billing did not give in this conversation.
- **Registration (C-05):** code reads the details back, then a code by SMS proves the phone, and only then the patient is saved. `visit_reason.py` turns the reason of the visit into a department (a fixed list, never the LLM). `reschedule` keeps the doctor of the visit.
- **Outgoing messages go through the outbox** (`events/outbox.py`), keyed by an idempotency key. Never call WhatsApp or SMS directly from a tool. The one exception is a one-time code (`tools/codes.py`): it is worth nothing later, so it is not queued.
- Chaos flags (`resilience/chaos.py`, Redis `anshin:chaos:<flag>`) must be honoured where the matching failure is simulated.
- Speech goes only through the `STTProvider` / `TTSProvider` interfaces in `speech/` (Role A). The implementations are `speech/sarvam_stt.py` and `speech/sarvam_tts.py` (Sarvam REST, `SARVAM_API_KEY`). Keep the interfaces.

## Wiring

- The engine never imports the api. Database access goes through `store.EngineStore` (api: `services/api/app/engine_store.py`; tests: `InMemoryStore`). Text channels save `session.ConversationState` in Redis between messages.
- Tools raise `tools.common.ToolError(reason)`; the reason goes back to the LLM unchanged. HTTP goes through `tools.common.http(ctx)` (timeouts from config) and `tools/fhir.py`.
- Prompts: `prompts/system.md` (rules, English) + `language.<lang>.md` + `per_state/<STATE>.md`, assembled by `prompts/builder.py`. Dates the caller hears come from code (`tools.common.spoken_label`), never from the model.

## Contracts

`models.py` mirrors `docs/CONTRACTS.md` and `apps/web/lib/types.ts`. Change all three together.

## Python style

- Python 3.11, full type hints, `async` for I/O, Pydantic v2 models.
- `ruff` + `black`, line length 100. Settings come from `config.Settings` only. Each new field has a safe default and goes into `.env.example`.
- No module-level side effects (network, file I/O) on import.

## Tests

`make test` (pytest, Python 3.11 container). Add a test with every rule change: guards, state machine, scorer, fallbacks, speech clients. Tests must not need network, models or keys (use `httpx.MockTransport`, `fakeredis`).
