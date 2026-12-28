# A-01: Sarvam speech-to-text and text-to-speech

**Owner:** Role A (name: Monalisha)  **Size:** M  **Needs:** S-01  **Due:** 17:30 IST
**Status:** In review (laptop checks pass; a real-microphone browser call in kn/hi/en and the AWS check after B-02 are still open)

## Goal
Calls hear and speak through Sarvam (Saaras STT, Bulbul TTS) instead of local Whisper and
SYSPIN. The local speech service and its 3 GB of models were already removed on 12 Dec, so calls
have no speech until this task lands. Sarvam keeps the AWS server small and makes Kannada
recognition better for the judges' calls.

## Keys and accounts needed
- `SARVAM_API_KEY`: dashboard.sarvam.ai → sign up → **API Keys** → create → copy. Put it in
  `.env` on your laptop; Role B puts it in the server `.env`. Add only the name to `.env.example`.
- `GEMINI_API_KEY` in `.env` to test full replies (optional for this task).

## Files you may edit
- `packages/anshin_core/anshin_core/speech/` (new `sarvam_stt.py`, `sarvam_tts.py`; update
  `__init__.py`, `health.py`, `fallback_stt.py`).
- `packages/anshin_core/tests/test_speech.py` (speech tests).
- `services/agent/` (choose the provider; captions setting).
- `data/eval_audio/README.md`.
- `services/agent/eval/stt_eval.py` (already moved there; it still calls the removed service).
- Shared, your lines only: `anshin_core/config.py` (Sarvam settings), `.env.example`,
  `Makefile` (`stt-eval`), `docs/DECISIONS.md` (one row; mark the replaced rows), `README.md` (speech
  section), `docs/ARCHITECTURE.md` and the README's Architecture
  section (speech), `docs/CONTRACTS.md` (remove the speech-service
  shapes).
- New: `evals/results/stt-sarvam-2026-12-12.md` (results only; tell Role C).

## Files you must not touch
- `services/api/`, `apps/web/`, `infra/`, `docker-compose.prod.yml` (Role B adds the Sarvam
  env there).
- `packages/anshin_core/` outside `speech/` except the config lines above.

## Steps
1. **Tag: done.** `whisper-local` was pushed on 12 Dec (the last commit with the local service).
2. **Read the docs** before you write the calls (checked 12 Dec, confirm again):
   - STT: `POST https://api.sarvam.ai/speech-to-text`, header `api-subscription-key`,
     `multipart/form-data`: `file`, `model` (`saaras:v4` is now the default; `saaras:v3` is
     legacy), `mode=transcribe`, `language_code` (`kn-IN` / `hi-IN` / `en-IN`, or `unknown` to
     detect). Raw PCM needs `input_audio_codec` and must be 16 kHz; a WAV file is simpler. At
     most **30 s of audio** per request. Response: `transcript`, `language_code`,
     `language_probability`.
   - TTS: `POST https://api.sarvam.ai/text-to-speech`, same header, JSON: `text` (max 2,500
     chars), `language_code` (the docs use this name, not `target_language_code`), `model`
     (`bulbul:v3`; the docs now recommend `bulbul:v4-flash`), `speaker` (must match the model),
     `pace` (0.5–2.0), `speech_sample_rate` (8000/16000/22050/24000/…), `output_audio_codec`
     (`wav`), `enable_preprocessing` (helps with numbers and mixed English). Response:
     `audios` = list of base64 strings.
   - Write anything that differs from this file into the "Notes" section below.
3. **`SarvamSTT`** in `speech/sarvam_stt.py`, same interface as `WhisperSTT.transcribe`
   (`stt_base.STTProvider`): wrap the PCM in a 16 kHz WAV, send it, map `kn-IN` → `kn` etc. into
   `Transcript` (`confidence` = `language_probability`, `model` = the Sarvam model, timings
   filled in). Send `unknown` only while the call's language is not locked. Clip audio longer
   than 30 s to the last 30 s. Timeout from config (`SARVAM_STT_TIMEOUT_MS`); on timeout or any
   HTTP error raise `StageTimeout("stt", …)` so the pipeline takes the existing fallback path
   (`on_stt_timeout` → keypad or callback). Never hang silently.
4. **`SarvamTTS`** in `speech/sarvam_tts.py`, same interface as `LocalTTS.synthesize`: one
   request per sentence, decode the base64 WAV, yield 100 ms `AudioChunk`s (copy `LocalTTS`'s
   chunking so barge-in still cancels fast). `style="calm"` → `pace` 0.85. Pick one female
   speaker per language by listening (the docs label `ishita` as female; check others in the
   Sarvam playground). Timeout → `StageTimeout("tts", …)`. Keep one `httpx.AsyncClient` per call.
5. **Choose the provider** with `SPEECH_PROVIDER` (`sarvam` default; the local classes stay in
   git history under the `whisper-local` tag, so delete them if nothing else uses them).
   `fallback_stt.get_fallback_stt` returns `None` for Sarvam (one STT path → keypad/callback), or
   one retry if you measure that it helps.
6. **Captions cost money now.** The pipeline re-transcribes the growing buffer about every
   second for live captions. Turn partials off for Sarvam (or set the interval to 2–3 s) and say
   which in the PR. Final captions still show.
7. **Readiness.** `speech_status()` returns `ready` when `SARVAM_API_KEY` is set and `down` with
   "Key not set: SARVAM" when not. Add `SARVAM` to `key_status` in `config.py` so `/status` and
   the UI banner show it. The agent must not crash without the key.
8. **Removal: done** on 12 Dec (service, volume, env vars, compose entries). When Sarvam is in,
   remove what still points at `SPEECH_URL` (`config.py`, `speech/health.py`,
   `whisper_stt.py`, `local_tts.py`, `fallback_stt.py`, `services/agent/scripts/call_smoke.py`).
9. **`make stt-eval` on Sarvam.** `stt_eval.py` is already in `services/agent/eval/`; make it call
   `SarvamSTT` directly (fixed language per folder, like the agent), and keep CER/WER, keyword
   hits and seconds per clip. Point the `Makefile` target at the new path.
10. Run it on `data/eval_audio/` and write the table (per language: clips, CER, WER, keyword
    hits, mean and p95 seconds per clip) to `evals/results/stt-sarvam-2026-12-12.md`. Put the
    Whisper numbers next to it if you still have them (README or DECISIONS).
11. Add a `docs/DECISIONS.md` row: Sarvam replaces local speech (why: Kannada accuracy, reply
    time, a 3 GB smaller server; cost per call). Update the README speech section.
12. `make test` and `make lint`.

## Done when
- [x] Tag `whisper-local` exists on GitHub (done 12 Dec).
- [x] `docker compose config -q` passes, and there is no `speech` service and no
      `speech_models` volume in any compose file (done 12 Dec).
- [ ] A browser call (laptop, then the AWS link once B-02 is up) hears Kannada, Hindi and
      English and answers with Sarvam voices; the dashboard latency page shows the turns.
      *Partly checked 12 Dec: a scripted LiveKit call (`make call-smoke`, Kannada clips) was heard
      exactly and answered with Sarvam audio, and its turns are in `/api/dashboard/latency`.
      Still open: a real-microphone browser call in kn, hi and en, and the AWS link (B-02).*
- [x] With `SARVAM_API_KEY` empty the stack still starts and the UI shows "Key not set: SARVAM".
      *(12 Dec: all services healthy; `/status` `keys.SARVAM.set=false`, speech `down`; the agent
      joins a call and sends "Key not set: SARVAM". The web banner reads `keys.SARVAM`; not looked
      at in a browser.)*
- [x] A forced STT failure (`/dev` → `stt` toggle) still goes to the keypad, then a callback.
      *(12 Dec: `make call-smoke CHAOS=stt` → "stt failed (stt exceeded 4000 ms) -> keypad" and the
      keypad prompt. The "2 = next offer, then a callback" step is engine code this task did not
      change; `test_keypad_2_moves_to_the_next_slot_then_a_callback` passes.)*
- [x] `make stt-eval` prints Sarvam CER/WER and seconds per clip; the results file is committed.
- [x] `make test` and `make lint` pass. *(154 tests; ruff + black, eslint, prettier, typecheck.
      On Windows Git Bash run `make test` with `MSYS_NO_PATHCONV=1`.)*

## Test
```bash
make up && make stt-eval LANGS="kn hi en" VERBOSE=1
make call-smoke CLIPS="kn/demo_01_book_bp" CALLER=pat_ravi   # hears a Sarvam reply
docker compose logs agent | grep -i -E "sarvam|stt|tts"
```
Then open http://localhost:3000/call, pick Kannada, say "ನಮ್ಮ ಅಮ್ಮನಿಗೆ BP check-up ಬೇಕು".

## Notes
Done 12 Dec by Jiten (Role C) for Role A, at the user's request.

- **Docs differences** (checked 12 Dec): the 30 s STT limit is guidance ("under 30 seconds"),
  not a stated hard limit; we still keep the last 30 s. The docs no longer say which speakers
  are female. `bulbul:v3` has 37 speakers (default `shubh`); `bulbul:v4-flash` uses
  `<name>_<lang>_<style>` personas. TTS sample rates: 8000–48000; the default is 22050, we send
  16000 (the agent plays 16 kHz).
- **Speaker:** `ishita` for all three languages (`SARVAM_TTS_SPEAKER`), not chosen by
  listening yet. Samples of ishita, kavya, priya, roopa and shreya in kn/hi/en were made for
  the team to compare; set the chosen one in `.env` and in this note.
- **Fallback:** no second STT model (`get_fallback_stt` returns `None`): timeout or error →
  keypad → callback. `SARVAM_STT_TIMEOUT_MS` = 4000.
- **Captions:** partials are off (`STT_PARTIAL_INTERVAL_MS=0`); final captions still show.
- **Timings:** STT 0.2–0.45 s per clip; TTS 0.8–1.2 s per sentence; live turn 1.7–1.9 s with
  the demo script (was 3.2–7.4 s on Whisper). Details: `evals/results/stt-sarvam-2026-12-12.md`.
- **Also fixed:** the speaker waited forever when a TTS request failed (the producer died and
  never ended the queue). It now skips that sentence and logs it.
- **Gemini key:** during the test the Gemini key in `.env` was refused ("Invalid Auth key"),
  so the live booking test used the demo script.

- **27 Dec, Role A:** speech now starts after about 0.25 s instead of 0.93 s (streaming).
  Results: `evals/results/calls-scripted-2026-12-27.md`. Still open: a real microphone, and AWS.

## Hand-off
Tell Role B: add `SPEECH_PROVIDER` and `SARVAM_API_KEY` to the
server `.env` and `docker-compose.prod.yml`, then redeploy. Tell Role C: the STT results file is
in `evals/results/`.
