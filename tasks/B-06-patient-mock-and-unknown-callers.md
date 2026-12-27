# B-06: Patient mock and unknown callers

**Owner:** Role B (name: Anurag)  **Size:** M  **Needs:** C-00  **Stage:** 1
**Status:** In review (all checks pass locally)

## Goal
The hospital mock can create a patient, and a chat can come from a number that is not on record.
C-05 needs both to register a new patient.

## Keys and accounts needed
None.

## Files you may edit
- `services/api/app/mocks/fhir.py`, `routers/whatsapp_sim.py`, `engine_store.py`,
  `routers/engine_rpc.py`, `db/models.py` + a migration, `scripts/mock_smoke.sh`, `scripts/chat.py`.
- Role C's files, in the same pull request: `anshin_core/store.py`, `store_http.py` (the new store
  method), `tests/`.
- Shared: `docs/CONTRACTS.md` + `models.py` + `types.ts`; `apps/web/app/whatsapp/`.

## Files you must not touch
- `services/agent/` (Role A), the engine's tools and prompts (C-05).

## Steps
1. `POST /mock/fhir/Patient`: a FHIR Patient with name, `birthDate` and phone. With
   `If-None-Exist: identifier=urn:anshin:idempotency|<key>` a repeat returns the same patient (200);
   a new one is 201; a missing name or date of birth is 400; the `booking` failure toggle gives 503.
2. A store method that links a hashed number to a patient, in all three stores (SQL, HTTP, memory).
3. **One turn function**, `run_whatsapp_turn(phone, body, lang)`, keyed by the hashed number, for
   the simulator now and the real webhook later. This is step 4 of B-05, done early.
4. `POST /api/whatsapp/messages` with `{phone, body, lang?}` for any number. Messages from an
   unknown number are stored without a patient, and move to the patient after registration.
5. The simulator page can start a chat from a new number. The thread list still works.

## Done when
- [x] `make mock-smoke` covers create, repeat, bad input and the failure toggle (67 checks).
- [x] A message from an unknown number gets a reply, and nothing crashes.
- [x] A seeded patient's chat works as before (`make chat`), in the same session.
- [x] `make migrate-check`, `make test` and `make lint` pass; the contract files match
      (`models.py` has no chat thread shape, so it did not change).

## Test
```bash
make mock-smoke && make migrate-check && make test
make chat ARGS="--phone 9845045567 --lang kn"
bash services/api/scripts/engine_e2e.sh en unknown      # 18 checks on a throwaway database
```

## Notes
- The turn function is `services/api/app/whatsapp_turn.py`. It takes the database session too:
  `run_whatsapp_turn(db, phone, body, lang)`.
- The store method is `link_identity`. A number that already belongs to a patient is never moved, so
  the caller must check `patient_id` on the result.
- A number can write on WhatsApp first and register by phone later. Two small fixes make that work:
  the resolver no longer stops at a number without a patient, and the next message joins the two.
- The chat session key changed from the patient id to the hashed number. `evals/run_conversations.py`
  read the old key, so it changed too.
- `mock_smoke.sh` now also runs on Windows, where Python 3 is called `python`.
- The simulator page has a "New number" button. Checked in a headless browser, not on a phone.

## Hand-off
C-05 starts. B-05 reuses the turn function.
