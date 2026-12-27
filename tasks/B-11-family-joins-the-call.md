# B-11: A family member joins the live call

**Owner:** Role B (name: Anurag)  **Size:** M  **Needs:** B-04, B-07  **Stage:** 3
**Status:** To do

## Goal
While the nurse is being rung, Lakshmi can bring her son Ravi into the same call. The doctor also
sees the questions that patients recorded (C-10).

## Files you may edit
- `services/api/app/` (invite, one-time link, questions table + migration), `apps/web/` (a join
  page, the call screen, the doctor's list).
- Shared: `docs/CONTRACTS.md` + `models.py` + `types.ts`.

## Files you must not touch
- `services/agent/` (Role A).

## Steps
1. **Consent first**: Lakshmi taps the button or says yes. Only a contact in `family_link` can be
   invited.
2. A one-time link that expires after 15 minutes, sent by WhatsApp. The identity in the room starts
   with `family-`, so the agent does not take Ravi for staff.
3. **The nurse always comes first.** An invitation never delays or stops the ladder.
4. A family member can talk and listen, and sees no patient record.
5. The doctor's list: each question with its transcript, and "answered". An open question becomes a
   callback that evening.

## Done when
- [ ] Ravi joins a live call from his own phone, and both hear each other.
- [ ] A used or expired link is refused, and so is a contact without a family link.
- [ ] The ladder goes on while Ravi is in the call.
- [ ] `make test`, `make lint`, `make migrate-check` and the web build pass.

## Test
A browser call as Lakshmi, the link opened on a second phone, and the nurse alert left alone.

## Notes
- Anshin stops talking when Ravi joins only after an agent change (`plan.md` section 11).
- On a WhatsApp call, check that the caller hears every person in the room.

## Hand-off
C-10 fills the questions. Demo step 1 uses the join link.
