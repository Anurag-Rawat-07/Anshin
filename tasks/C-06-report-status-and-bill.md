# C-06: Report status and bill estimate

**Owner:** Role C (name: Jiten), with Role B's mock  **Size:** M  **Needs:** C-04  **Stage:** 1
**Status:** In review (every check passed on a computer, 2026-12-28; not on the server, not in a spoken call)

## Goal
A caller can ask "is my report ready?" and "how much will it cost?". Anshin says "ready" or "not
ready", never a result, and gives a price only as an estimate from the billing system.

## Keys and accounts needed
None new.

## Files you may edit
- New: `packages/anshin_core/anshin_core/tools/report_status.py`, `tools/bill_estimate.py`.
- `tools/registry.py`, `tools/guards.py`, `tools/context.py`, `identity/resolver.py`, `session.py`,
  `journey/transitions.py`, `prompts/`, `safety/output_filter.py`, `tests/`.
- Role B's files, with their review: `services/api/app/mocks/fhir.py` (`DiagnosticReport`),
  `data/seed/`, `services/api/app/db/` (one migration), `scripts/mock_smoke.sh`.
- Shared: `config.py` and `.env.example` (`BILLING_BASE_URL`), `docs/CONTRACTS.md`.

## Files you must not touch
- `services/agent/` (Role A).

## Steps
1. Mock: FHIR `GET /DiagnosticReport?patient=<id>` with `status` `registered` or `final` and the
   test name. It never has a result or a conclusion, so no code path can leak one.
2. `report_status(patient_id)`: the caller is verified in this call, and is the patient or has
   `family_link.reports_consent`. Ravi has no consent in the seed, so he is refused.
3. Carry `reports_consent_for` from the resolver into the call context and the session (it is
   dropped today).
4. `bill_estimate(service)`: uses the existing billing mock. No verification is needed. An unknown
   service opens a callback. The reply always says "estimate".
5. Allow both tools in every state except `ESCALATED`.
6. "What does my report say?" gets a person, never an answer.

## Done when
- [x] A verified patient hears "ready" or "not ready" for their own report.
- [x] Ravi is refused for Lakshmi's report, and the reply does not say whether one exists.
- [x] An estimate matches the billing mock, and an unknown service opens a callback.
- [x] `make test`, `make lint`, `make mock-smoke` and `make migrate-check` pass.

## Test
```bash
make test && make mock-smoke && make migrate-check
make chat ARGS="--phone 9845045567 --lang en"
```

## Notes
- `identity/resolver.py` says that report requests need an OTP. This task gives only a status, so
  date of birth is enough. Add a row to `docs/DECISIONS.md` if we keep it that way.
  Kept: row 47.

## Result (2026-12-28)
- Tests: 281 engine, 225 agent, 57 api. `make mock-smoke` 77 of 77 on a second api with its own
  database, `make migrate-check` clean at `0006`, and the ten test conversations 10 of 10.
- Chats with the real LLM on a copy, in English, Kannada and Hindi: own report ready and not ready,
  Ravi refused for Lakshmi with the same line, "is it normal?" got a callback, ECG 350 and a
  doctor's visit 500 as estimates, a knee MRI opened a callback.
- "What does my report say?" opens a callback (`create_callback`), not a handoff: a handoff would
  stop the caller's bookings and ring a nurse for a question that is not urgent. That choice is the
  LLM's, from its instructions. Code only guarantees that a result is not said.
- Somebody who calls from an unknown number and passes the one-time code can book, but is refused
  for reports (row 47).
- Open: a native speaker should read the new Kannada and Hindi lines (`report_private`,
  `bill_estimate`, `price_callback`). The scripted demo without an LLM key does not know the two
  new questions. Role B's review of the mock, the seed and migration `0006`.

## Hand-off
C-09 adds report and bill questions to the scenarios.
