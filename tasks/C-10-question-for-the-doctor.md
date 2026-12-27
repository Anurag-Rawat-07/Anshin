# C-10: The patient's question for the doctor

**Owner:** Role C (name: Jiten)  **Size:** S  **Needs:** B-11, C-05  **Stage:** 3
**Status:** To do

## Goal
At the end of a booking, Anshin asks "What do you want to ask the doctor?" and the doctor gets the
patient's own words.

## Files you may edit
- `packages/anshin_core/anshin_core/` outside `speech/` (one tool, prompts, tests), `evals/`.

## Files you must not touch
- `services/agent/` (Role A).

## Steps
1. Tool `save_question(text)`, allowed after a booking. It stores the words as spoken and the call.
2. Ask once, only after the confirmation, and accept "no".
3. Ask whether the patient needs help from the gate. A yes opens a ticket for staff.
4. A clinical question is stored, never answered. An urgent one still escalates (safety runs first).

## Done when
- [ ] A question said on a call or chat shows on the doctor's screen (B-11).
- [ ] An urgent question goes to the nurse.
- [ ] `make test` and `make lint` pass.

## Test
```bash
make test
make chat ARGS="--phone 9845045567 --lang kn"
```

## Notes
- The voice clip needs the saved call audio (an agent change, `plan.md` section 11). Until then the
  doctor sees the transcript only.

## Hand-off
Tell the team that the demo can show it.
