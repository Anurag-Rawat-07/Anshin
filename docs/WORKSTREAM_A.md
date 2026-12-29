# Workstream A: voice, calls, handoff, WhatsApp calling

State on 2026-12-27, branch `role-a/a-03`. Owner: Role A.

## What is proven, and how (27 December)

"Scripted" is a synthetic voice in a real LiveKit Cloud room with real Sarvam and Gemini. It is not
a person, a microphone or a phone. Numbers: `evals/results/calls-scripted-2026-12-27.md`.

| Area | Tests with fakes | Scripted call | Real browser call | Real WhatsApp call |
|---|---|---|---|---|
| Booking, moving a visit, callback when booking fails | Passed | Passed | **Not run** | **Not run** |
| Three languages, switching, interrupting | Passed | Passed | **Not run** | **Not run** |
| Emergency → nurse joins, both hear each other | Passed | Passed (speech recognised both ways) | **Not run** | **Not run** |
| Nurse absent, leaves, reconnects | Passed | Not run | **Not run** | **Not run** |
| Speech recognition down, caller hangs up | Passed | Passed | **Not run** | **Not run** |
| Webhook: signature, duplicates, retries, bad input | Passed | Passed against the running api | – | **Not run** |
| Accept / end a call through the connector | Passed (fake LiveKit) | Cannot be scripted | – | **Not run** |
| Reply within 1.5 s | – | **Missed**: p50 2.7 s, p95 6.0 s | **Not run** | **Not run** |

**WhatsApp calling and nurse handoff are not complete.** They are complete only after the real
tests below pass.

End-of-speech wait, measured with the real Silero model on the 15 clips in `data/eval_audio`
(recorded clips, not calls): 550 ms and 450 ms keep every clip as one turn; 350 ms splits 2 and
250 ms splits 3. The default stays 550 ms (`VAD_MIN_SILENCE_MS`) until calls confirm 450.

## Results of 2026-12-26 (local Docker stack, real LiveKit Cloud and Gemini)

| Check | Kind of test | Result |
|---|---|---|
| Join a room, agent joins, tampered token refused | real external API | PASS |
| Caller and "nurse" receive each other's audio, mute works, Anshin silent | real LiveKit rooms, scripted tones (no people) | PASS |
| Caller hangs up before staff join → callback ticket | real LiveKit rooms, scripted | PASS |
| Unidentified caller presses 0 → callback ticket | real LiveKit rooms, scripted | PASS |
| Unidentified caller presses 0 → case with a Join button | real LiveKit rooms, scripted | **FAIL** (needs api + engine change) |
| 28 emergency sentences (kn, hi, en) | typed text, real safety service | 23 before, 28 after new phrases; 0 of 14 ordinary sentences flagged |
| 10 conversations with Gemini | typed text, throwaway DB | 8 pass; 2 need `register_patient` |
| Engine reply, first real sentence | typed text, 11 turns, no speech | p50 2.5 s, max 4.0 s (with holding line: p50 1.2 s, max 3.5 s) |
| Speech-to-text, text-to-speech, spoken calls, full reply time | – | **BLOCKED**: Sarvam answers 403 (key invalid) |
| Nurse in a real browser, WhatsApp call | – | **NOT TESTED** |

The emergency and person phrases added to `data/safety/` need a check by a nurse and by native
Kannada and Hindi speakers.

## Changes later on 2026-12-26 (simulated tests only, no paid request)

| Change | Checked how |
|---|---|
| An emergency is acted on while an earlier reply is still being worked out | simulated: under 0.5 s with an LLM that takes 2 s |
| Pieces of one sentence are checked for safety together and answered once | simulated |
| A cough or "hmm" no longer ends in silence; two lines never overlap | simulated |
| "It is booked" is only said if the hospital's system confirmed it; the same for "the nurse has joined" | simulated, kn/hi/en sentences |
| No answer, a crash, or speech services down: something is said, and a call back is only promised with a ticket | simulated |
| A dropped connection has 6 s to come back; staff without a microphone are noticed | simulated |
| Fixed lines are kept between calls; connections stay open between turns | simulated |
| Two idle worker processes instead of four | real container: "event loop blocked" warnings at start-up from many (up to 752 ms) to 0 and 1 in two starts |
| Safety classifier over one open connection | real local service, 40 requests: p50 20 → 13 ms, p95 29 → 18 ms |

**Not measured:** the effect on real calls. A network connection to Sarvam takes about 65 ms and
to Gemini about 50 ms (no API request made), which is roughly what each turn can save there.

Known limits: the rules match words, not meaning, so "no chest pain" and "a heart attack two
years ago" also go to the nurse. The phrase lists have **not** been reviewed by a clinician or by
native Kannada and Hindi speakers, and neither have the new lines in `lines.py`.

## What happens on a handoff

1. The engine escalates; the caller hears the nurse line at once.
2. The api rings the nurse, then the backup, then opens an urgent callback (B-07). Meanwhile a
   quiet caller hears a waiting line every 10 seconds. If no nurse-queue case could be saved, the
   agent opens the urgent callback itself (due in 5 minutes).
3. Nobody joins within `STAFF_WAIT_S` (45 s) → a ticket, and the caller is told what staff know.
   A call back is promised only if the caller's number is on record. If nothing could be saved,
   the caller is told that staff could not be reached.
4. Staff join → Anshin is silent. They leave → Anshin reads the journey: released → it carries
   on; closed → it says goodbye; still open, or it cannot tell → it asks staff again.
5. The caller hangs up before anyone joins → a ticket to call them back.

Only staff leave `ESCALATED`. The agent only reads that.

**Open decision (hospital):** what to say in an emergency when nobody joins. Anshin gives no
advice such as "call 112" (DECISIONS 45) unless someone responsible approves the words.

## Tests without keys

Python 3.11 with `services/agent` requirements plus
`pytest pytest-asyncio fakeredis httpx fastapi sqlalchemy asyncpg pgvector`. From the repo root, in Git Bash on Windows
(use `:` instead of `;` on Linux and macOS):

```bash
export DATA_DIR="$PWD/data" PYTHONPATH="$PWD/packages/anshin_core;$PWD/services/agent"
python -m pytest -c services/agent/pyproject.toml services/agent/tests
(export PYTHONPATH="$PWD/packages/anshin_core;$PWD/services/api"; cd services/api && python -m pytest tests)
```

With the stack up, `docker compose exec -T api python - < services/api/scripts/whatsapp_webhook_smoke.py`
checks the running webhook's signature check with made-up events. It is not a call.

## Test calls

`services/agent/eval/campaign/README.md`: the scripted calls and the exact steps for the ten real ones.
To compare settings such as `VAD_MIN_SILENCE_MS=450`, run the same scripted calls before and after.

## Real test: does the caller hear the nurse?

Nurse in the room, or audio published, is **not** a pass. A real phone on mobile data; caller
and nurse in separate places.

1. The caller reports chest pain; Anshin hands over; the nurse joins from the dashboard.
2. The nurse reads out a random 4-digit code the caller has never seen; the caller writes it down.
3. The caller reads out a different code; the nurse writes it down.
4. The nurse mutes and reads a third code: the caller must hear nothing.
5. The nurse unmutes and reads a fourth code: the caller must hear it.
6. Anshin stays silent throughout.

Pass: every code right, both ways, on 3 of 3 calls. If it fails on WhatsApp, stop: no custom
audio workaround.

| Date | Call | Nurse → caller | Caller → nurse | Muted: silent? | After unmute | Anshin silent? |
|---|---|---|---|---|---|---|
| | | | | | | |

## Needed before a real WhatsApp call

Built, tested without Meta: the webhook (`services/api/app/routers/whatsapp_webhook.py`) and the call
handling (`services/api/app/whatsapp_calls.py`). `services/wa_call_bridge/` was the first version;
it is not used (`plan.md` N13).

1. Role B reviews both files (they are in Role B's folder), then deploys them on the public address.
2. On the server's `.env`: `WHATSAPP_TOKEN`, `WHATSAPP_PHONE_NUMBER_ID`, `WHATSAPP_APP_SECRET`,
   `WHATSAPP_VERIFY_TOKEN` (any long random text), `WHATSAPP_CONNECTOR_ENABLED=true`, and
   `LIVEKIT_URL=wss://…`, `LIVEKIT_API_KEY`, `LIVEKIT_API_SECRET`. A dashboard test token lasts about a
   day; use a system user's token for the demo.
3. In Meta's dashboard, WhatsApp → Configuration: callback URL `https://<host>/webhooks/whatsapp`, the
   same verify token, then subscribe to the fields `calls` and `messages`.
4. Switch calling on for the number. It is off by default. On the server, with the two values from `.env`:
   ```bash
   curl -X POST "https://graph.facebook.com/v23.0/$WHATSAPP_PHONE_NUMBER_ID/settings" \
     -H "Authorization: Bearer $WHATSAPP_TOKEN" -H "Content-Type: application/json" \
     -d '{"calling": {"status": "ENABLED"}}'
   ```
   Meta may ask for a payment method on the WhatsApp account.
5. Check: `docker compose exec -T api python - < services/api/scripts/whatsapp_ready.py`. It makes no call.
6. Only one agent may run on the LiveKit project, or a laptop may take the call.
7. Call the number from a phone on the test number's recipient list. The api log says what happened.

### The same test on your own computer

The server stays as it is. Meta has one webhook address per app, so while it points to your computer
the server gets no WhatsApp events.

1. Put the settings of step 2 into your own `.env`, then `docker compose up -d` (api and agent).
2. `make whatsapp-tunnel` (needs ngrok with an account). It lets through only the webhook. Keep it
   open while you test, and press Ctrl+C at the end.
3. In step 3 above, use `https://<the ngrok address>/webhooks/whatsapp`. Steps 4 to 7 are the same.

### If LiveKit refuses

The api log then says "whatsapp call is not enabled for this project". Only LiveKit can change that.
Ask in their community Slack or with the form on the connector's documentation page:

> Please enable the WhatsApp connector for our project. Project ID: p_… (LiveKit Cloud → Settings →
> Project). We accept user-initiated WhatsApp Business calls with AcceptWhatsAppCall, Cloud API
> version 27.0, and get "whatsapp call is not enabled for this project". It is a hackathon prototype
> of a hospital receptionist with a few test calls a day. We need it by <date>.

Never send them the API secret or the WhatsApp token.

Not built: ending a call from our side. If the agent crashes, the caller has to hang up.

- Done in B-07: an unidentified emergency is a real nurse-queue case with a Join button.

## When this branch meets `main`

- `docs/DECISIONS.md` and `plan.md` conflict in one place each: keep both sides.
- `main` has C-04 (fixed lines after an escalation). The agent's tests pass with it, and none of its
  lines is blocked by the agent's checks. Without it, a caller who waits for the front desk and then
  reports an emergency may not reach the nurse, so do not deploy this branch without `main`.
- After the merge, add `waiting_nurse_voice_1` and `_2` to `WARM_LINES` in `pipeline.py`.

## Before the demo

- The demo data ages: its dates are set once, on the first start. After a few days "move my visit"
  has no visit to move. Role B resets it on the server shortly before the demo.
- Lakshmi's demo case starts with the nurse, so Ravi cannot book for her until staff close it.

## For Role C, from the scripted calls

- A visit can be moved before the caller has agreed to the new time.
- "Medicine OPD" is sometimes answered with the hospital's general hours.
- A token question gets a call back, then Anshin asks which department to book.
- Unidentified callers leave no transcript.
