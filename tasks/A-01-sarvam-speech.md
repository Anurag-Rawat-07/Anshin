# A-01: Sarvam speech-to-text and text-to-speech

**Owner:** Role A (name: Monalisha)  **Size:** M  **Needs:** S-01  **Due:** 17:30 IST
**Status:** To do

## Goal
Calls hear and speak through Sarvam (Saaras STT, Bulbul TTS) instead of local Whisper and
SYSPIN, and the local speech service and its 3 GB of models leave the stack. This makes the AWS
server small and fast, and makes Kannada recognition better for the judges' calls.

## Keys and accounts needed
- `SARVAM_API_KEY`: dashboard.sarvam.ai → sign up → **API Keys** → create → copy. Put it in
  `.env` on your laptop; Role B puts it in the server `.env`. Add only the name to `.env.example`.
- `GEMINI_API_KEY` in `.env` to test full replies (optional for this task).

## Files you may edit
- `packages/anshin_core/anshin_core/speech/` (new `sarvam_stt.py`, `sarvam_tts.py`; update
  `__init__.py`, `health.py`, `fallback_stt.py`).
- `packages/anshin_core/tests/test_speech.py` (speech tests).
- `services/agent/` (choose the provider; captions setting).
- `services/speech/` (delete it).
- `data/eval_audio/README.md`.
- New: `services/agent/eval/stt_eval.py` (moved from `services/speech/eval/`).
- Shared, your lines only: `anshin_core/config.py` (Sarvam settings), `.env.example`,
  `Makefile` (`stt-eval`), `docs/DECISIONS.md` (one row; mark the replaced rows), `README.md` (speech
  section), `docs/ARCHITECTURE.md` and the README's Architecture
  section (speech), `docs/CONTRACTS.md` (remove the speech-service
  shapes).
- `docker-compose.yml`: remove the `speech` service, the `speech_models` volume, `SPEECH_URL`
  and `WHISPER_*`/`TTS_ENGINE` lines, and the agent's `depends_on: speech`. **Tell Role B** (owner)
  in the PR description.
- New: `evals/results/stt-sarvam-2026-12-12.md` (results only; tell Role C).

## Files you must not touch
- `services/api/`, `apps/web/`, `infra/`, `docker-compose.prod.yml` (Role B adds the Sarvam
  env there).
- `packages/anshin_core/` outside `speech/` except the config lines above.

## Steps
1. **Tag first.** On an up-to-date `main`: `git tag whisper-local && git push origin whisper-local`.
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
8. **Remove the speech service**: delete `services/speech/`, its compose service and volume,
   and `SPEECH_URL`, `WHISPER_*`, `TTS_ENGINE` from `.env.example` and the compose env. Keep
   `embed_models` (safety + RAG).
9. **`make stt-eval` on Sarvam.** Move `stt_eval.py` to `services/agent/eval/`, call
   `SarvamSTT` directly (fixed language per folder, like the agent), and keep CER/WER, keyword
   hits and seconds per clip. Point the `Makefile` target at the new path.
10. Run it on `data/eval_audio/` and write the table (per language: clips, CER, WER, keyword
    hits, mean and p95 seconds per clip) to `evals/results/stt-sarvam-2026-12-12.md`. Put the
    Whisper numbers next to it if you still have them (README or DECISIONS).
11. Add a `docs/DECISIONS.md` row: Sarvam replaces local speech (why: Kannada accuracy, reply
    time, a 3 GB smaller server; cost per call). Update the README speech section.
12. `make test` and `make lint`.

## Done when
- [ ] Tag `whisper-local` exists on GitHub.
- [ ] `docker compose config -q` passes, and there is no `speech` service and no
      `speech_models` volume in any compose file.
- [ ] A browser call (laptop, then the AWS link once B-02 is up) hears Kannada, Hindi and
      English and answers with Sarvam voices; the dashboard latency page shows the turns.
- [ ] With `SARVAM_API_KEY` empty the stack still starts and the UI shows "Key not set: SARVAM".
- [ ] A forced STT failure (`/dev` → `stt` toggle) still goes to the keypad, then a callback.
- [ ] `make stt-eval` prints Sarvam CER/WER and seconds per clip; the results file is committed.
- [ ] `make test` and `make lint` pass.

## Test
```bash
make up && make stt-eval LANGS="kn hi en" VERBOSE=1
make call-smoke CLIPS="kn/demo_01_book_bp" CALLER=pat_ravi   # hears a Sarvam reply
docker compose logs agent | grep -i -E "sarvam|stt|tts"
```
Then open http://localhost:3000/call, pick Kannada, say "ನಮ್ಮ ಅಮ್ಮನಿಗೆ BP check-up ಬೇಕು".

## Notes
(Write docs differences, chosen speakers and measured timings here.)

## Hand-off
Tell Role B: the speech service is gone; add `SPEECH_PROVIDER` and `SARVAM_API_KEY` to the
server `.env` and `docker-compose.prod.yml`, then redeploy. Tell Role C: the STT results file is
in `evals/results/`.
