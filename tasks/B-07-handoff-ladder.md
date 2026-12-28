# B-07: Handoff ladder

**Owner:** Role B (name: Anurag), with Role C's rules  **Size:** L  **Needs:** C-04  **Stage:** 1
**Status:** To do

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
- [ ] An ignored alert reaches the backup, then opens an urgent callback, with no LLM involved.
- [ ] A nurse who joins stops the ladder. A nurse who only clicks Accept does not.
- [ ] A hang-up before anyone joins opens the callback within 2 seconds.
- [ ] An unknown caller with chest pain is in the nurse queue and on the ladder.
- [ ] An api restart in the middle of a ladder does not lose or repeat a step.
- [ ] The three numbers on the dashboard match the database.
- [ ] `make test`, `make lint` and `make migrate-check` pass; the three contract files match.

## Test
```bash
make test && make migrate-check
make eval-conversations CASES="06 07"
```
Then a browser call: say "chest pain since morning", and leave the alert alone.

## Notes
- **An unknown caller's number is stored only as a hash** (B-06), so a callback ticket for them shows
  nobody to call. The urgent callback must keep the number itself while the ticket is open.
- The spoken line every 10 seconds needs an agent change (`plan.md` section 11). The api already
  sends the message that the agent needs.
- A WhatsApp message to the nurse with a join link needs B-04. Add it there if time allows.

## Hand-off
Tell Role A the message contract. B-10 and B-11 build on this.
