# B-07: Handoff ladder

**Owner:** Role B (name: Anurag), with Role C's rules  **Size:** L  **Needs:** C-04  **Stage:** 1
**Status:** Merged, PR #23 (tested end to end on a computer, also with real speech; not on the server, and no person has made the call yet)

## Goal
No urgent caller is ever dropped. Code owns an urgent call until a person is speaking with the
caller or an urgent callback is open. Today nothing happens if no nurse answers.

## Keys and accounts needed
None new. The nurse, the backup and the caller are three browsers or phones in the test.

## Files you may edit
- New: `services/api/app/handoff_ladder.py` (the worker).
- `services/api/app/` (`main.py`, `db/models.py` + a migration, `engine_store.py`,
  `routers/escalations.py`, `routers/dashboard.py`), `apps/web/` (nurse page, alerts, call screen,
  dashboard numbers).
- Role C's files, in the same pull request: `anshin_core/handoff/ladder.py` (new: the rules, as
  pure functions), `tools/escalate.py`, `store.py`, `store_http.py`, `tests/`.
- Shared: `docs/CONTRACTS.md` + `models.py` + `types.ts`; `config.py`, `.env.example`.

## Files you must not touch
- `services/agent/` (Role A). Write the contract; see Notes.

## Steps
1. **First fix the gap: an unknown caller with chest pain gets no row in the nurse queue.**
   `escalate` writes a row only when the journey is saved, and `escalation.journey_id` cannot be
   empty. Let it be empty, and always write the row. This changes the contract in three files.
2. Add `ladder_step`, `next_action_at`, `rung_to` and `joined_at` to `escalation`. Rows from the
   seed have no `next_action_at`, so they never ring.
3. Worker, like the outbox: poll every second with `FOR UPDATE SKIP LOCKED`. The nurse is rung at
   0 s, the backup at 20 s, and an urgent callback opens at 40 s. All times are settings. The
   ringing goes on after the callback opens.
4. **Only a person in the call stops the ladder.** The worker asks LiveKit for a `staff-`
   participant in the room. "Accept" gives a short grace time, then the ladder goes on. If LiveKit
   does not answer, treat it as "nobody joined".
5. **Hang-up**: if the call ends before a person joins, open the urgent callback at once. A chat has
   no call to join, so it goes straight to the callback step after the backup is rung.
6. Add what the caller says while waiting to the nurse's card.
7. Nurse page: a loud alert that repeats until someone answers, with who was rung and when.
8. Call screen: "Ringing the nurse", from a LiveKit data message that the api sends.
9. Dashboard: urgent calls, median time to a person, dropped handoffs. A dropped handoff is an
   urgent case with no person and no callback.

## Done when
- [x] An ignored alert reaches the backup, then opens an urgent callback, with no LLM involved.
- [x] A nurse who joins stops the ladder. A nurse who only clicks Accept does not.
- [x] A hang-up before anyone joins opens the callback within 2 seconds.
- [x] An unknown caller with chest pain is in the nurse queue and on the ladder.
- [x] An api restart in the middle of a ladder does not lose or repeat a step.
- [x] The three numbers on the dashboard match the database.
- [x] `make test`, `make lint` and `make migrate-check` pass; the three contract files match.

## Test
```bash
make test && make migrate-check
make ladder-smoke                                # real LiveKit calls, short times, 36 checks
make eval-conversations CASES="06 07"
```
Then a browser call: say "chest pain since morning", and leave the alert alone.

## Notes
Built 28 December by Jiten, with Role A's and Role B's permission. The rules are in
`anshin_core/handoff/ladder.py`, the worker in `services/api/app/handoff_ladder.py`, and the numbers
and tickets in `handoff_cases.py`.

- **Settings:** `HANDOFF_BACKUP_S`, `HANDOFF_CALLBACK_S`, `HANDOFF_REPEAT_S`, `HANDOFF_GRACE_S`.
- **One urgent ticket per case.** The voice agent also opens one (nobody joined, hang-up, staff
  left); it gets the ladder's ticket back.
- **Hang-up** is seen in two ways: `call.ended` from the agent, or an empty room in LiveKit. So it
  also works if the agent has crashed.
- **The patient calls again** while the case is open: the case moves to the new call and the ladder
  starts from the top, so a nurse can join.
- **The agent change is done too** (`staff.py`): a quiet caller hears one of the two approved waiting
  lines every 10 seconds, until a person joins.
- **Real speech, on a computer:** "severe chest pain" in English and the Kannada clip
  `demo_05_chest_pain`. The nurse was rung within 0.5 s of the transcript, the backup after 20 s, and
  one urgent ticket opened after 40 s.
- **For B-08:** `escalation.rung_to` (who, first and last time, how often), `ringing_since`,
  `joined_at`, `accepted_by`.
- **Still a mock:** the pager. Staff see and hear the alert only on an open dashboard page, and a
  browser plays the sound only after one click on the page.
- An unknown caller who presses 0 or asks for a person now has a row in the nurse queue as well.

Before the build:
- **An unknown caller's number is stored only as a hash** (B-06), so a callback ticket for them shows
  nobody to call. The urgent callback must keep the number itself while the ticket is open.
- The spoken line every 10 seconds needs an agent change (`plan.md` section 11). The api already
  sends the message that the agent needs.
- A WhatsApp message to the nurse with a join link needs B-04. Add it there if time allows.

## Hand-off
Tell Role A the message contract. B-10 and B-11 build on this.
