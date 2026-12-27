# A-03: WhatsApp call bridge

> **Scope changed on 27 December 2026: use LiveKit's WhatsApp connector, do not build this bridge**
> (`plan.md` N13, `docs/DECISIONS.md` #37). The steps below are the old plan. Role A rewrites them.
> B-03 hands each verified call event to `services/api/app/whatsapp_calls.py`.

**Owner:** Role A (name: Monalisha)  **Size:** L  **Needs:** A-02, B-03, B-02  **Due:** 21:30 IST
**Status:** To do

## Goal
A patient calls the WhatsApp test number from their phone and talks to Anshin. Our bridge
answers the call over WebRTC (aiortc) and joins a LiveKit room as the caller, so the agent,
the dashboard and the nurse handoff work exactly as for a browser call. This is step 1 of the
six-step demo and the riskiest task tonight.

## Keys and accounts needed
- `WHATSAPP_TOKEN`, `WHATSAPP_PHONE_NUMBER_ID`, `WHATSAPP_GRAPH_VERSION` (from B-03; the bridge
  calls `/<PHONE_NUMBER_ID>/calls`).
- `LIVEKIT_URL`, `LIVEKIT_API_KEY`, `LIVEKIT_API_SECRET` (from A-02).
- `IDENTITY_HASH_SALT`: must be the **same** value as the api's (default `anshin-dev-salt`), or
  the agent cannot find the caller.
- A phone on the test number's recipient list (S-01), on **mobile data**.

## Files you may edit
- `services/wa_call_bridge/` (new: `Dockerfile`, `pyproject.toml`, `bridge/…`, `scripts/`,
  `CLAUDE.md`).
- `services/agent/` (WhatsApp-call tweaks in the pipeline, see step 8).
- Shared, your lines only: `anshin_core/config.py`, `.env.example` (`WA_CALL_BRIDGE_URL`,
  `WA_BRIDGE_STUN_URL`, …), `docs/CONTRACTS.md` (api → bridge event shape, room naming),
  `docs/DECISIONS.md` (aiortc row: a new dependency needs one).
- Role B's files, with their review: the `calls` branch of
  `services/api/app/routers/whatsapp_webhook.py` (forward to the bridge),
  `docker-compose.prod.yml` (the `wa_call_bridge` service). Agree the shape with Role B first.

## Files you must not touch
- `services/api/` outside the webhook's calls branch; `apps/web/`; `infra/` (ask Role B for
  security-group changes).

## Steps
1. **Read the Meta Calling docs** (user-initiated calls, reference, FAQ) and note differences
   below. Checked on 12 Dec:
   - Connect webhook: `entry[].changes[]` with `field: "calls"`, `value.calls[]` with `id`
     (call id), `from`, `to`, `event: "connect"`, `direction: "USER_INITIATED"`, `timestamp`,
     `session: {sdp_type: "offer", sdp}`. `from` can be missing if the user has a username;
     `value.contacts[]` may carry `wa_id`.
   - Answer: `POST /<PHONE_NUMBER_ID>/calls` with
     `{"messaging_product": "whatsapp", "call_id": "…", "action": "pre_accept", "session": {"sdp_type": "answer", "sdp": "…"}}`,
     then the **same body and the same SDP** with `"action": "accept"` (a different SDP errors).
     Success is `{"success": true}`. Send media only after accept returns 200. Answer within
     **about 30–60 s** of the connect webhook, or the caller sees "Not answered".
   - Media: Opus at 48000 Hz (PCMU/PCMA also offered), one audio track, DTLS-SRTP (`a=fingerprint`
     needed), SDP lines end with `\r\n`. Meta is **ICE-lite**: our side must be ICE
     **controlling**, or ICE can stall. No trickle ICE: put all candidates in the answer.
   - End: `POST …/calls` with `"action": "terminate"`, even after an RTCP BYE. The terminate
     webhook has `event: "terminate"` and `status` `COMPLETED` or `FAILED` (unanswered calls are
     COMPLETED with no duration). A terminate webhook can arrive **before** the connect webhook.
2. **Contract with Role B.** The api answers Meta's webhook at once and forwards each
   `value.calls[]` item (plus `value.contacts`) to `POST {WA_CALL_BRIDGE_URL}/events`. Write the
   shape in `docs/CONTRACTS.md`. Until B-03 lands, test with a saved connect payload.
3. **Service skeleton**: FastAPI + uvicorn, `aiortc`, `livekit` (rtc + api), `httpx`. Own
   `Dockerfile` (python:3.11-slim). Every outbound call has a timeout from config. Health
   endpoint `/health`. Never crash on a bad event; log and terminate that call.
4. **Answer the call** (on `connect`):
   - `RTCPeerConnection` with a public STUN server (`WA_BRIDGE_STUN_URL`, for example
     `stun:stun.l.google.com:19302`) so the answer has a public (server-reflexive) candidate.
   - `setRemoteDescription(offer)`, add the outgoing audio track (step 6), `createAnswer`,
     `setLocalDescription`, wait until ICE gathering is complete, then send the SDP with CRLF.
   - **Check the ICE role**: log whether aiortc is controlling when the offer has `a=ice-lite`.
     If it is not, force it before the checks start.
   - `pre_accept`, then `accept` with the identical SDP. Start sending agent audio only after
     accept's 200; send silence before that.
   - Do all of this well inside 30 s (target under 5 s). Log each step with a timestamp.
5. **Caller → room**: create room `anshin-wa-<hex>`, mint a token for identity
   `wa-<first 12 hex of the caller hash>` with metadata
   `{"lang": "kn", "caller_hash": hash_identity("phone", from), "caller_masked": "WhatsApp ••••<last4>", "channel": "whatsapp"}`
   (the agent already resolves `caller_hash` like the browser's caller ID). Decode the caller's
   track (`av.AudioFrame`), downmix to mono 16-bit, and publish it through `rtc.AudioSource`
   (48 kHz; the agent resamples to 16 kHz itself).
6. **Room → caller**: subscribe to **every** remote audio track in the room except your own —
   the agent and any `staff-` participant (the nurse in demo step 4) — mix them, and feed a
   custom aiortc `MediaStreamTrack` that returns 20 ms 48 kHz frames with correct `pts`
   (silence when there is nothing to play).
7. **Hang up**: on the terminate webhook, close the peer connection, leave and delete the room.
   When the peer connection goes `failed`/`closed`, or the agent leaves, or a max call length
   (`WA_CALL_MAX_S`, for example 900) passes: send `terminate` to Meta, then close the room.
   Ignore a terminate for an unknown call id; remember it briefly in case its connect arrives
   late.
8. **Agent tweaks** (`services/agent/`), only for `channel == "whatsapp"` in the participant
   metadata:
   - The bridge does not forward DTMF, so skip the keypad language menu; lock the language from
     the first utterance (Sarvam `language_code=unknown`).
   - After STT fails, open a callback instead of the keypad prompt.
   - Tag `call.started` so the dashboard can show "WhatsApp call" (check the contract; change
     it with Role B if a field is needed).
9. **Local test without Meta**: `scripts/fake_meta.py` makes an aiortc offer, posts a connect
   event to the bridge, plays a WAV from `data/eval_audio/kn/` and records what comes back. Run
   it on Linux or on the server; host networking does not work on Docker Desktop.
10. **Deploy with Role B**: `wa_call_bridge` in `docker-compose.prod.yml` with
    `network_mode: host`. The api reaches it through `host.docker.internal` (add
    `extra_hosts: ["host.docker.internal:host-gateway"]` to the api) or another way Role B
    prefers. aiortc uses the Linux ephemeral UDP ports (32768–60999) unless you limit them;
    tell Role B which range the security group must open.
11. **Real phone test**: from a recipient phone on mobile data (not only Wi-Fi), call the test
    number. Then a second call on Wi-Fi.
12. Add the aiortc row to `docs/DECISIONS.md` and a short `services/wa_call_bridge/CLAUDE.md`.
    `make test`, `make lint`.

## Done when
- [ ] On the AWS server, a call from a real phone on mobile data is answered within 5 s and the
      caller hears Anshin's greeting.
- [ ] The caller books a slot in Kannada; the dashboard shows the call live with transcript and
      tool log, as for a browser call.
- [ ] "Chest pain since morning" hands off: the agent stops, the nurse joins from the dashboard,
      and caller and nurse hear each other.
- [ ] Hanging up on the phone closes the room; hanging up from our side sends `terminate`.
      Both show a terminate webhook (`COMPLETED`) in the api log.
- [ ] A call with the bridge down does not crash the api; the caller sees "Not answered".
- [ ] `make test` and `make lint` pass.

## Test
```bash
# on the server
docker compose -f docker-compose.prod.yml logs -f wa_call_bridge api agent
python services/wa_call_bridge/scripts/fake_meta.py --wav data/eval_audio/kn/demo_01_book_bp.wav
```
Then call the WhatsApp test number from a recipient phone on mobile data and follow the log
lines: connect → pre_accept 200 → accept 200 → ICE connected → room joined → agent audio →
terminate.

## Notes
(Docs differences, ICE role findings, UDP range used, timings from connect to accept.)

## Hand-off
Tell Role B the UDP range and the bridge env names for the server `.env`. Tell everyone when
the first real call works, so A-04 and S-02 can use it. If it does not work by 21:30, say so:
the browser call is the backup for demo step 1.
