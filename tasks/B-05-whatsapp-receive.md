# B-05: WhatsApp receive

**Owner:** Role B (name: Anurag)  **Size:** M  **Needs:** B-04  **Due:** 22:00 IST
**Status:** Merged, PR #22. Tested against a fake Meta, and on 28 December real messages and calls from a phone
arrived on a team computer; the test on the server is open

## Goal
A patient's real WhatsApp message reaches the same journey as their call and gets a reply in
their language, once, even if Meta sends the webhook twice. This is demo step 3 (Lakshmi moves
her visit in Hindi and Anshin already knows her).

## Keys and accounts needed
None new (B-03 and B-04 keys, `DEMO_PHONE_MAP` on the server).

## Files you may edit
- `services/api/app/routers/whatsapp_webhook.py` (messages branch),
  `services/api/app/routers/whatsapp_sim.py` (move the turn logic into a shared function; the
  engine-call part is shared with Role C: ask them to review), new helpers in `services/api/app/`.
- `services/api/app/db/` (migration if the thread table needs a change).
- `apps/web/` dashboard parts (show real threads).
- Shared, your lines only: `docs/CONTRACTS.md` (+ `models.py`, `types.ts` if a shape changes).

## Files you must not touch
- `packages/anshin_core/` (Role C): reuse `resolve_caller`, `apply_caller`, `handle_turn` as
  they are. If the engine needs a change, ask Role C.

## Steps
1. **Read the docs** for the `messages` webhook (text message shape, `contacts[]`) and note
   differences below. Expected: `value.messages[]` with `from` (digits, with country code), `id`
   (`wamid…`), `timestamp`, `type`, `text.body`; `value.contacts[].profile.name`.
2. **Dedupe** by message id: Redis `SET wa:msg:<id> 1 NX EX 86400` (or a unique column). A
   repeat does nothing and still returns 200.
3. **Window**: store the time of the patient's last inbound message (B-04 uses it for the
   24-hour rule).
4. **One turn function**: move the body of `whatsapp_sim.send` into a shared
   `run_whatsapp_turn(phone, body, lang)` used by both the simulator and the webhook. The
   session key is per number (for example `wa:<hospital>:<hash of the number>`), so a real
   message and a simulated one for the same patient continue the same session.
5. **Identity**: `resolve_caller(store, HOSPITAL_ID, "whatsapp", from)` (it also falls back to
   the phone identity). Known → the patient and family links (Lakshmi is known). Unknown → the
   engine asks for name and date of birth and an OTP, as today.
6. **Language**: real WhatsApp has no language picker. Detect the script of the message
   (Kannada letters → `kn`, Devanagari → `hi`, else the session or the patient's preferred
   language). Lakshmi's preferred language is Kannada, but she writes in Hindi in step 3; the
   reply must be Hindi.
7. **Reply through the outbox**: enqueue the reply as a WhatsApp row (no template; it is inside
   the 24-hour window) so B-04's dispatcher sends it and tracks its status. Keep the simulator's
   direct reply path when no token is set.
8. **Other message types** (voice note, image, location): reply once, in the patient's language,
   that Anshin reads text messages and can take a call; do not run the engine.
9. **Dashboard**: inbound and outbound real messages appear in the patient's thread and as
   `whatsapp.message` events. Messages from unknown numbers must not break the thread list.
10. `make test`, `make lint`, `make chat ARGS="--phone 9845045567 --lang kn"` (the simulator still
    works), redeploy.

## Done when
- [ ] On the AWS link, Lakshmi's phone sends "मेरी अपॉइंटमेंट कल शाम को कर दो" (or similar) and
      gets a Hindi reply that knows her booking; the reschedule goes through the guards.
- [ ] The same journey shows the call and the WhatsApp turns on the dashboard.
- [x] Re-posting the same webhook body gives no second reply. *(fake Meta)*
- [x] A message from an unknown recipient number gets the verification flow, not a crash. *(fake Meta)*
- [x] The simulator (`/whatsapp`, `make chat`) still works with no token set.
- [x] `make test` and `make lint` pass.

## Test
```bash
make chat ARGS="--phone 9845045567 --lang kn"           # local simulator still works
docker compose -f docker-compose.prod.yml logs -f api | grep -i -E "webhook|wa:msg|turn"
```
Send messages from the Lakshmi phone; re-send one captured webhook body with a valid signature
and check that no second reply arrives.

## Notes
- Step 4 (one turn function, keyed by the phone number) is done earlier, in B-06:
  `run_whatsapp_turn(db, phone, body, lang)` in `services/api/app/whatsapp_turn.py`. Unknown numbers
  already have their own thread in the list (step 9).
- Built 28 December by Jiten, with Role B's permission: `services/api/app/whatsapp_receive.py`.
- **Senders can hide their number** (WhatsApp usernames, 2026). Meta then sends `from_user_id`
  and no `from`. They get answers too, but Anshin must ask them for a number.
- Clearly English messages get an English answer. Kannada or Hindi in Latin letters keeps the
  chat's language, or the patient's preferred one.
- The number of a person who is not on record is kept in the outbox only until the reply is sent.

## Hand-off
Tell the team: demo steps 2 and 3 work on AWS. Tell Role C: C-01 can run WhatsApp-channel cases
through the shared turn function; C-03 can list the test number.
