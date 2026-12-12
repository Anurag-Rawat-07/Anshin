# services/agent (Role A)

**Speech is Sarvam** (`anshin_core.speech.get_stt()` / `get_tts()`): one STT request per utterance, one TTS request per sentence. Every request costs money. Without `SARVAM_API_KEY` the agent stays in the room and sends "Key not set: SARVAM".

The LiveKit Agents worker: one `CallPipeline` (`agent/pipeline.py`) per caller room.

- Pipeline: Silero VAD (LiveKit) → speech-to-text at end of turn → safety → `orchestrator.handle_turn` → output filter → text-to-speech (Sarvam after task A-01).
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
