# STT eval: Sarvam Saaras, 12 December 2026

Command: `make stt-eval MODELS="saaras:v4 saaras:v3" MODES="transcribe codemix"` (task A-01),
run on the laptop stack with `SARVAM_API_KEY` set. Clips: `data/eval_audio/` (synthetic
MMS-TTS speech: 9 Kannada, 3 Hindi, 3 English; one paid request each). The language is fixed
per folder, as in a call. "Keyword hits" = clips whose reference has a HIGH safety keyword
(for example ಎದೆ ನೋವು) where the transcript still triggers it. Seconds are the full request
round trip from the api container.

| model | mode | lang | clips ok | CER | WER | mean s | p95 s | keyword hits |
|---|---|---|---|---|---|---|---|---|
| saaras:v4 | transcribe | kn | 9/9 | 2.5% | 2.0% | 0.29 | 0.43 | 4/4 |
| saaras:v4 | transcribe | hi | 3/3 | 0.0% | 0.0% | 0.29 | 0.34 | 1/1 |
| saaras:v4 | transcribe | en | 3/3 | 1.5% | 10.7% | 0.30 | 0.40 | 1/1 |
| saaras:v4 | codemix | kn | 9/9 | 15.6% | 20.4% | 0.33 | 1.07 | 4/4 |
| saaras:v4 | codemix | hi | 3/3 | 16.5% | 9.1% | 0.24 | 0.31 | 1/1 |
| saaras:v4 | codemix | en | 3/3 | 3.0% | 10.7% | 0.26 | 0.32 | 1/1 |
| saaras:v3 | transcribe | kn | 9/9 | 0.6% | 2.0% | 0.25 | 0.37 | 4/4 |
| saaras:v3 | transcribe | hi | 3/3 | 0.0% | 0.0% | 0.44 | 0.89 | 1/1 |
| saaras:v3 | transcribe | en | 3/3 | 1.5% | 10.7% | 0.23 | 0.25 | 1/1 |
| saaras:v3 | codemix | kn | 9/9 | 16.6% | 22.4% | 0.25 | 0.41 | 4/4 |
| saaras:v3 | codemix | hi | 3/3 | 16.5% | 9.1% | 0.20 | 0.21 | 1/1 |
| saaras:v3 | codemix | en | 3/3 | 1.5% | 10.7% | 0.21 | 0.24 | 1/1 |

## The local Whisper build, for comparison

From `docs/DECISIONS.md` #21 and #28 (same clips, measured 29 November 2026 on a laptop CPU):
Kannada fine-tuned Whisper small CER 5.3% (tiny 9.1%), stock Whisper small on Hindi CER
16.5%, 3 of 4 safety keywords, about 2.1 s per Kannada final transcript.

## What the numbers say

- **Chosen: `saaras:v4`, mode `transcribe`** (the defaults). Every clip transcribed, every safety
  keyword found, about 0.3 s per clip.
- The only Kannada error for v4 is `demo_03_eleven_ok`: v4 writes "ಹನ್ನೊಂದು" (eleven) as "11".
  That is why v3 scores 0.6% on Kannada. Digits are fine for the engine.
- The English WER of 10.7% comes from "check up" → "checkup" and "hi" → "i": no meaning lost.
- `codemix` writes English words in Latin script ("BP checkup"), and these references write
  them in Kannada or Devanagari script, so its CER looks worse. It is not worse at hearing.
- These are synthetic voices. Real callers (noise, phone audio) will score worse: add real
  recordings to `data/eval_audio/` and run it again.

## Live calls (same day)

`make call-smoke` with `kn/demo_01_book_bp`, `demo_02`, `demo_03` (scripted LiveKit caller,
demo script instead of Gemini). Stage timings from `/api/dashboard/latency`:

| turn | end of turn | transcript (STT) | safety | first sentence | first audio | total |
|---|---|---|---|---|---|---|
| 1 | 0.58 s | 0.39 s | 0.06 s | 0.06 s | 0.62 s | 1.71 s |
| 2 | 0.58 s | 0.39 s | 0.06 s | 0.02 s | 0.82 s | 1.86 s |
| 3 | 0.58 s | 0.31 s | 0.03 s | 0.02 s | 0.80 s | 1.73 s |

Calls on the local Whisper build in the same table took 1.8–4.2 s for the transcript alone
and 3.2–7.4 s per turn. Gemini adds its own first-sentence time on top of these numbers.
