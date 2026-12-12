# services/speech (Role A)

**Task A-01 in `plan.md` removes this service: Sarvam replaces it, and the git tag `whisper-local` keeps it. Don't extend it.**

Local speech for Anshin: faster-whisper STT and female SYSPIN TTS voices (MMS-TTS as fallback). It needs no API keys and runs inside Docker.

- Run on CPU only. faster-whisper uses `compute_type="int8"`. Don't add CUDA or GPU images.
- STT is routed by language (`speech/models.route`):
  - `kn` → `WHISPER_MODEL_KN` (default `vasista22/whisper-kannada-small`);
  - `hi`/`en` → `WHISPER_MODEL` (default `small`);
  - fallbacks are `WHISPER_FALLBACK_MODEL_KN` / `WHISPER_FALLBACK_MODEL`.
  Always pass `task="transcribe"` and the fixed language.
- `language=auto` is for a call's first utterance only. Detect among kn/hi/en (renormalised), never across all Whisper languages: Whisper calls Kannada Sinhala.
- Transformers fine-tunes are converted to CTranslate2 int8 with `ct2-transformers-converter` on first start (`speech/convert.py`), cached in `/models/ct2/`. Never convert at build time.
- Keep the safety nets: the decode cap (greedy, no temperature retries, `MAX_TOKENS_PER_AUDIO_S`), Devanagari→Kannada, and repetition trimming (`speech/text_fix.py`).
- Any change to models or decoding: run `make stt-eval` (with `MODELS=... LANGS=... VERBOSE=1` to compare) and report CER and ms per clip before/after. Eval clips live in `data/eval_audio/<lang>/` (`.wav` + `.txt`).
- TTS default is `TTS_ENGINE=syspin`: Anshin's voice is a woman's in all three languages (SYSPIN VITS, `speech/syspin.py`, pinned commits, CC-BY-4.0, credited in README). Load them with `torch.jit.load` only, and keep `SyspinVoice.synthesize` running the parts itself: the export's own `forward` cuts input at 235 tokens and has no speed control.
- MMS-TTS (`facebook/mms-tts-kan`, `-hin`, `-eng`, male) is loaded for a language only when its SYSPIN voice can't load, or with `TTS_ENGINE=mms`.
- Every `/tts` text goes through `speech/tts_text.prepare` first: numbers and times as words, Latin words (names, departments, WhatsApp) in the voice's script. The SYSPIN voices have no digits, and the kn/hi ones no Latin letters; unknown characters are silently skipped. Add new words Anshin says to `LEXICON`.
- Indic Parler-TTS stays behind `TTS_ENGINE=indic_parler` (gated: needs a Hugging Face login). It also needs `--build-arg INSTALL_PARLER=true`. MMS stays loaded as its fallback.
- Download models on first start into the `speech_models` volume (`/models`). Never download at build time and never bake weights into the image.
- `/health` must answer instantly (always 200) with `{"status": "loading"|"ready", "models": {...}}`. Load models in the background thread in `speech/models.py`, never in a request or in startup code that blocks.
- While a model is loading, return 503 `{"status": "loading"}`. Never hang, never crash.
- Keep the `/stt` and `/tts` shapes stable. They are in `docs/CONTRACTS.md` ("Speech service"), and `anshin_core/speech/whisper_stt.py` + `local_tts.py` depend on them. If a shape must change, update CONTRACTS.md and both clients in the same commit.
- Run inference off the event loop (`run_in_threadpool`), one lock per model.
- Port 8001 is internal only. Other services use `SPEECH_URL=http://speech:8001`.

Check it:
```bash
docker compose exec api python -c "import httpx;print(httpx.get('http://speech:8001/health').json())"
```
