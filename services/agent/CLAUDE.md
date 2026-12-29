# services/agent (Role A)

**Speech is Sarvam** (`anshin_core.speech.get_stt()` / `get_tts()`): one STT request per utterance, one TTS request per sentence. Every request costs money. Without `SARVAM_API_KEY` the agent stays in the room and sends "Key not set: SARVAM".

The LiveKit Agents worker: one `CallPipeline` (`agent/pipeline.py`) per caller room.

- Pipeline: Silero VAD (LiveKit), only for speech that is louder than the background of the call (`near.py`) → speech-to-text at end of turn → safety → `orchestrator.handle_turn` → output filter → text-to-speech (Sarvam after task A-01).
- **Stream the LLM output sentence by sentence into TTS.** Synthesise the next sentence while the current one plays (`agent/speaker.py`). Never wait for the full reply.
- Live captions while the caller speaks are **off by default** (`STT_PARTIAL_INTERVAL_MS=0`): each partial is a paid Sarvam request. With a value (e.g. 2500) the agent re-transcribes the growing buffer that often (data topic `captions`). Final captions always show. Partials are best effort and never block a turn.
- **Barge-in:** when the caller starts talking, stop playback immediately (`Speaker.stop()` cancels the task and clears the LiveKit queue). Record only the words actually played (`turn.reply` with `interrupted=true`). Safety HIGH uses the same stop.
- **Record stage timings every turn** with `StageTimer`: `end_of_turn`, `transcript`, `safety`, `llm_first_sentence`, `filter_first_audio`. Publish `stage.timing`. Report the real numbers, never fake them.
- Tools slower than 700 ms → holding line (`agent/holding.py`, lines in `anshin_core/prompts/holding_lines.yaml`).
- **Never crash; idle or degrade instead:**
  - LLM key missing → `listen_only`: transcribe, run safety, say the localized "key not set" line;
  - speech down (no `SARVAM_API_KEY`) → stay in the room, send `agent_status` `{"voice": "loading"}`, poll, then greet;
  - one failed turn must not end the call (`_turn_worker` catches).
- Publish live events through `anshin_core.events.journey_events.publish` (Redis `anshin:events`). The api persists and broadcasts them.
- Keypad: data topic `dtmf`, `{"digit": "1"}`. "0" = a person. When STT times out or fails (there is one Sarvam STT path, no fallback model) the caller hears a keypad prompt built from the last `check_slots` offer (`anshin_core/keypad.py`): 1 = that slot (an ordinary engine turn, so the LLM still proposes the booking), 2 = the next offer, then a callback.
- The agent shares LiveKit's network namespace (see DECISIONS #1). Reach other services by name (`redis`, `api`).

Test a call without a browser: write a small script that mints a token with `livekit.api.AccessToken("devkey", "secret")`, joins a room as `caller-test`, publishes a WAV from `data/eval_audio/` through `rtc.AudioSource`, and prints the `captions` / `agent_status` data messages. Run it with the agent image: `docker compose run --rm --no-deps -v $PWD/script.py:/tmp/t.py:ro --entrypoint python agent /tmp/t.py`.

- **Handoff follow-up** is `agent/staff.py`: nobody joins (`STAFF_WAIT_S`), staff leave, or no nurse-queue case could be saved. The api does the ringing (B-07) and says so on the data topic `handoff`; meanwhile a quiet caller hears a waiting line every 10 seconds. It never changes the journey; it only reads it. Lines only the agent says are in `agent/lines.py`.
- **Order of a turn:** `_hear` (transcription, then safety) starts when the caller stops speaking, beside whatever else is going on; `_answer` acts on it in order. The LLM is never asked before `_hear` has finished, and an emergency does not wait for an earlier reply. Don't run the LLM in parallel with safety to save time.
- **If the caller goes on speaking**, nothing is said; the pieces are checked and answered together (`_pending`). If a noise cut Anshin off, she goes on with what was left (`_unsaid`).
- **Bookings:** `replies.claims_booking` finds "it is booked" sentences; `_put_checked` only lets them out if `book_slot`/`reschedule` succeeded in this call (or, for an existing appointment, FHIR has one). It is a list of patterns: add real sentences it misses to `tests/test_replies.py`.
- **Fixed lines** (`lines.py`, and the shared ones in `line_cache.SHARED_LINES`) are kept in `/tmp/anshin-lines` in the container, so they are paid for once. Replies are never stored.
- HTTP clients come from `net.py` (connections stay open between turns). Only one `Speaker.say` plays at a time.
- Staff in the room without a microphone are not "joined": the caller is told, and later gets a ticket.
- After a hang-up, `CallPipeline._settle` still acts on what the caller had said (up to `SETTLE_S`), so a cut-off emergency reaches staff.
- A caller whose last call stopped before the booking gets `greeting_again` in the language of that call (`_calls_again`, `anshin_core/journey/unfinished.py`, DECISIONS #68). If the api is slow or down, they get the usual greeting.
- While Anshin waits for an answer the caller hears soft typing (`typing_sound.py`, `Speaker._next`), and "one moment" after `FIRST_WORD_S`. There is no typing before fixed lines, such as the greeting and the emergency lines.
- WhatsApp callers (`metadata.channel == "whatsapp"`) are voice calls without a keypad.
- Simulated tests: `services/agent/tests` (how to run: `docs/WORKSTREAM_A.md`).
