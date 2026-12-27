# C-11: Messages that put the key fact first

**Owner:** Role C (name: Jiten), with Role B's scheduler and pages  **Size:** M  **Needs:** B-04, B-07  **Stage:** 3
**Status:** To do

## Goal
Each message says the most useful thing first. Do them in this order and stop when time runs out.

## Files you may edit
- `packages/anshin_core/anshin_core/prompts/` (`messages.yaml`, `holding_lines.yaml`, `system.md`),
  `followups.py`, `tools/create_callback.py`, `tests/`, `apps/web/components/patient/`.
- Role B's files, with their review: `services/api/app/mocks/queue.py`, `journey_jobs.py`,
  `outbox_dispatcher.py`, `apps/web/components/CallRoom.tsx`.

## Files you must not touch
- `services/agent/` (Role A), so "say it again, slower" is not in this task.

## Steps
1. **Doctor running late**: "Dr. Rao is running 40 minutes late. Leave at 10:00, not 9:20."
2. **Missed callback**: "We said we'd call by 4 pm and didn't. Sorry. You are now first in line."
   Send it only after code has moved the ticket up.
3. **Waiting for the nurse** (call screen): "Ringing the nurse", then "Nurse Priya has your
   details" only after she accepts.
4. **First words**: "I'm Anshin, the hospital's AI assistant. Take your time."
5. **Upset caller**: one short acknowledgement, then the next step. No claim of feelings.
6. **Booking message**: short messages, with the time in the first line. Leave the department and
   the reason out of the first line, because it shows on a locked phone.
7. **The day after an urgent call**: "Did you get the help you needed?" with Yes and Call me.
8. **Listen button** in the patient app that reads each card aloud.

## Done when
- [ ] Each item that is done has a test or a screenshot, in kn, hi and en. Notes lists the rest.
- [ ] The call lab checks: the first line has the time, no question is asked twice, at most three
      facts per reply, every promised callback is met or apologised for.
- [ ] `make test` and `make lint` pass.

## Test
```bash
make test && make outbox-smoke
```

## Notes
(Which items are done.)

## Hand-off
Tell the team which messages changed, for the demo script.
