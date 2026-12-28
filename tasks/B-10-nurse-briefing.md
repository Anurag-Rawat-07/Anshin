# B-10: Nurse briefing

**Owner:** Role B (name: Anurag)  **Size:** S  **Needs:** B-07  **Stage:** 2
**Status:** To do

## Goal
The nurse hears a short summary before their microphone opens, so the caller does not have to
repeat anything.

## Keys and accounts needed
- `SARVAM_API_KEY`. Without it the nurse sees the text, and the microphone opens as today.

## Files you may edit
- `services/api/app/routers/escalations.py`, `apps/web/components/StaffCallRoom.tsx`, the nurse page.
- Shared: `docs/CONTRACTS.md` + `models.py` + `types.ts`.

## Files you must not touch
- `packages/anshin_core/anshin_core/speech/` and `services/agent/` (Role A): use `get_tts()` as it is.

## Steps
1. An endpoint that reads the handoff card aloud. Code writes the text from the card; no LLM.
2. Keep it under about 10 seconds: who, what they said, since when.
3. The browser plays it, then opens the microphone. "Skip" opens the microphone at once.
4. If the voice fails or takes more than 2 seconds to start, show the text and open the microphone.
   A briefing must never delay a person.

## Done when
- [ ] The nurse hears the summary, then the caller.
- [ ] Skip, a missing key and a failed voice request each open the microphone at once.
- [ ] `make test`, `make lint` and the web build pass.

## Test
A browser call with "chest pain since morning", then join from `/dashboard/nurse`.

## Notes
(Anything that differs.)

## Hand-off
Demo step 1 uses it.
