# C-05: Register a new patient

**Owner:** Role C (name: Jiten)  **Size:** M  **Needs:** B-06  **Stage:** 1
**Status:** To do

## Goal
An unknown caller registers and books in one conversation. This is one of the three required
journeys, and it cannot run today (N6): tests 01 and 03 fail for this reason.

## Keys and accounts needed
- `GEMINI_API_KEY` in `.env`, for the test run.

## Files you may edit
- New: `packages/anshin_core/anshin_core/tools/register_patient.py`.
- `tools/registry.py`, `tools/guards.py`, `tools/context.py`, `tools/fhir.py`, `session.py`,
  `journey/transitions.py`, `orchestrator.py` (bind the journey), `prompts/`, `tests/`.
- `evals/` (cases 01 and 03, the runner's "no registration tool" branch).

## Files you must not touch
- `services/agent/` (Role A).

## Steps
1. Tool `register_patient(name, dob, phone?, relation?, confirm)`, allowed in `VERIFY_CALLER`. On
   success the journey moves to `COLLECT_DETAILS`.
2. **Code forces the read-back.** The first call saves nothing: it stores the details as pending
   and returns them to be read back. The second call saves only if the details are the same, and
   only in a **later** caller turn, so the LLM cannot confirm for the caller.
3. Phone: on WhatsApp the number is known. On a call from an unknown number, ask for it (the
   confirmation needs it) and read back the last four digits.
4. **Link the number to the new patient only if it is proven**: it is the number they are calling
   or writing from, or they read back an OTP. Otherwise a typed number could belong to a stranger.
5. Guards: a real date of birth, not in the future; a name with letters; a match on name and date
   of birth, or on phone, is refused with "already on record, verify by OTP".
6. A son may register his mother. He can book for her in this call only; a lasting family link
   needs her consent at the front desk.
7. Save with `POST /Patient` and `If-None-Exist`, so a retry never makes a second patient. If the
   booking system is down, open a callback and never say "registered".
8. Update cases 01 and 03: `caller: unknown`, with a turn that confirms the read-back.

## Done when
- [ ] Tests 01 and 03 pass: an unknown caller registers and books in one conversation.
- [ ] Unit tests: nothing is saved without a read-back, on a changed detail, or in the same turn.
- [ ] Unit test: an existing patient's name and date of birth are refused.
- [ ] Unit test: an unproven number is not linked to the patient.
- [ ] `make test`, `make lint` and `make eval-conversations` pass (10 of 10, or a note per FAIL).

## Test
```bash
make test
make eval-conversations CASES="01 03"
make eval-conversations
```

## Notes
(Anything that differs.)

## Hand-off
Tell the team that the "new patient" journey works. C-09 adds 10 cases for it.
