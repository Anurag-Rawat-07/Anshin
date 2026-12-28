# A-03: WhatsApp call bridge

> **Scope changed on 27 December 2026: use LiveKit's WhatsApp connector, do not build this bridge**
> (`plan.md` N13, `docs/DECISIONS.md` #37). The steps below are the old plan. Role A rewrites them.
> B-03 hands each verified call event to `services/api/app/whatsapp_calls.py`.

**Owner:** Role A (name: Monalisha)  **Size:** L  **Needs:** A-02, B-03, B-02  **Due:** 21:30 IST
**Status:** In progress (2026-12-27). Uses LiveKit's WhatsApp connector from the api
(`services/api/app/whatsapp_calls.py`, `plan.md` N13), not the aiortc steps below. The webhook
check of B-03 is built with it. Simulated tests only: no real WhatsApp call yet. Waiting for:
review by Role B, a deploy, and Meta's webhook and calling settings.
Details: docs/WORKSTREAM_A.md

## Goal
A patient calls the WhatsApp number from their phone and talks to Anshin. The agent, the dashboard
and the nurse handoff work as for a browser call.

## Design (team decision of 27 Dec, `plan.md` N13, `docs/DECISIONS.md` 37)

```
WhatsApp → Meta → POST /webhooks/whatsapp (api) → LiveKit's WhatsApp connector
         → LiveKit Cloud room → Anshin agent → Sarvam + engine → back to the caller
```

LiveKit Cloud answers Meta's call and carries the audio. We run no media server, open no UDP port
and add no Compose service. The first version of this task, an aiortc bridge in
`services/wa_call_bridge/`, is **not used and not to be revived**; its steps are in git history.

| Part | Where |
|---|---|
| Webhook: handshake, signature, size limit, event parsing | `services/api/app/routers/whatsapp_webhook.py` (B-03) |
| Accept and end calls, duplicates, retries, room and identity | `services/api/app/whatsapp_calls.py` |
| No keypad on WhatsApp: no language menu, a callback if speech recognition fails | `services/agent/agent/pipeline.py` |
| Shape of the room and metadata | `docs/CONTRACTS.md` |

## Keys and accounts needed
On the server: `LIVEKIT_URL` (`wss://`), `LIVEKIT_API_KEY`, `LIVEKIT_API_SECRET`, `WHATSAPP_TOKEN`,
`WHATSAPP_PHONE_NUMBER_ID`, `WHATSAPP_APP_SECRET`, `WHATSAPP_VERIFY_TOKEN`,
`WHATSAPP_CONNECTOR_ENABLED=true`. The connector may also have to be enabled for our LiveKit project.

## Steps
1. [x] Build the parts above; tests with a fake LiveKit in `services/api/tests/`.
2. [x] Scripted calls that join a room as the connector would (`services/agent/eval/campaign/`).
3. [ ] Role B reviews the two api files and deploys.
4. [ ] Keys on the server, Meta's webhook and calling switched on, `whatsapp_ready.py` shows
   nothing MISSING (steps: `docs/WORKSTREAM_A.md`).
5. [ ] First real call. If the api log says the connector is "not enabled for this project", send
   LiveKit the request in `docs/WORKSTREAM_A.md`.
6. [ ] The nurse test in `docs/WORKSTREAM_A.md`, with two people.

## Done when
- [ ] On the AWS server, a call from a real phone on mobile data is answered within 5 s and the
      caller hears Anshin's greeting.
- [ ] The caller books a slot in Kannada; the dashboard shows the call live with transcript and
      tool log, as for a browser call.
- [ ] "Chest pain since morning" hands off: the agent stops, the nurse joins from the dashboard,
      and caller and nurse hear each other.
- [ ] Hanging up on the phone closes the call on the dashboard.
- [ ] With the connector refused or switched off, the api keeps running and says why in its log.
      *(Simulated only so far.)*
- [ ] `make test` and `make lint` pass. *(27 Dec: the same tests and Python linters pass without
      `make`; the web linters were not run, no web file changed.)*

## Test
```bash
docker compose exec -T api python - < services/api/scripts/whatsapp_ready.py
docker compose exec -T api python - < services/api/scripts/whatsapp_webhook_smoke.py
docker compose logs -f api agent
```
Then call the number from a recipient phone on mobile data.

## Notes
- **No real WhatsApp call has been made.** Everything above step 3 is simulated.
- Meta gives us 30 to 60 s to answer. Calling is off by default for a number.
- Ending a call from our side is not built; the caller hangs up.
- A question to LiveKit about a made-up call answered "call not found", not "not enabled for this
  project". That is promising, not proof.

## Hand-off
Tell everyone when the first real call works, so A-04 and S-02 can use it. Until then the browser
call is the backup for demo step 1.
