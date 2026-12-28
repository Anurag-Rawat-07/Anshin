# Test calls: SCRIPTED calls (synthetic voice, not real calls)

- **Date:** 2026-12-27 14:19 UTC
- **Server:** laptop
- **Models:** saaras:v4, bulbul:v3 (ishita), gemini-3.5-flash-lite
- **LiveKit:** Cloud
- **Connected:** 13 of 13. **Passed:** 12 of 13.

| Reply time, all calls | turns | p50 ms | p95 ms | max ms | within 1.5 s |
|---|---|---|---|---|---|
| Caller hears the first sound | 36 | 2666 | 6027 | 6089 | 3% |
| Caller hears the real answer (not 'one moment'), estimated | 32 | 5737 | 9210 | 10430 | 3% |
| Agent's own measurement, first sound sent | 33 | 2052 | 2480 | 3137 | 6% |

| # | Kind | Lang | Scenario | Result | Turns | First sound p50 / p95 ms | Notes |
|---|---|---|---|---|---|---|---|
| 1 | scripted browser | kn | Ravi books Amma's BP check-up | PASS | 5 | 2586 / 2746 | greeting after 2.5 s |
| 2 | scripted browser | hi | Reschedule an existing visit | PASS | 4 | 2610 / 2999 | greeting after 3.5 s |
| 3 | scripted browser | en | New booking, Medicine OPD, with an interruption | PASS | 4 | 2398 / 2608 | greeting after 2.9 s; interrupted: silent after 166 ms |
| 4 | scripted browser | kn | Chest pain since morning, the nurse joins | PASS | 1 | 1377 / 1377 | greeting after 1.4 s; caller understood 100% of the nurse; nurse understood 100% of the caller |
| 5 | scripted browser | en | OPD timings question, then the caller switches to Hindi | **FAIL** | 2 | 2386 / 2476 | Anshin did not say '10'; greeting after 1.7 s |
| 6 | simulated WhatsApp | kn | Ravi books Amma's BP check-up | PASS | 5 | 2623 / 2723 | greeting after 1.4 s |
| 7 | simulated WhatsApp | hi | A patient moves their visit | PASS | 4 | 2846 / 3966 | greeting after 1.4 s |
| 8 | simulated WhatsApp | en | Token / queue question | PASS | 3 | 2835 / 3145 | greeting after 1.9 s |
| 9 | simulated WhatsApp | kn | Chest pain, the nurse joins | PASS | 1 | 2266 / 2266 | greeting after 1.7 s; caller understood 100% of the nurse; nurse understood 100% of the caller |
| 10 | simulated WhatsApp | hi | Booking switched off, a callback instead | PASS | 4 | 3019 / 3219 | greeting after 1.6 s |
| x1 | simulated WhatsApp | en | Speech recognition down, a callback instead of silence | PASS | 2 | 6027 / 6089 | greeting after 2.3 s |
| x2 | scripted browser | hi | Hangs up right after reporting chest pain | PASS | 1 | - / - | greeting after 2.3 s |
| x3 | scripted browser | en | Speech recognition down in the browser, the keypad prompt | PASS | 1 | 5737 / 5737 | greeting after 1.3 s |

Real here: LiveKit rooms, Sarvam, the LLM, the engine and its records. Not real: the caller (Sarvam's voice, no microphone or phone network) and, for WhatsApp, Meta and LiveKit's WhatsApp connector. Do not count these as the A-04 calls.

## Seen in the transcripts, not in the checks

- **Call 5, failed:** asked for the medicine OPD, Anshin gave the hospital's general hours (8 to 2, 5 to
  8). The approved text says General Medicine is 10 to 1. An earlier run got it right. Owner: Role C.
- **Call 7, passed:** Anshin moved the visit to 8:30 on the day the caller asked for before the caller
  had picked a time. Nothing in the engine requires a yes first. Owner: Role C.
- **Call 8, passed:** Anshin cannot look up the token queue. It offered a call back, then carried on as
  if the caller wanted a booking. Owner: Role C.
- **Reply time misses the 1.5 s budget.** Most of the wait is the LLM: its first word takes about
  1 to 1.2 s at best and sometimes over 4 s, and a turn with a tool asks it twice. The laptop also ran
  voice detection slower than realtime. Repeat on the server.

## Earlier runs the same day

The first full run had 8 of 13. Two reschedules failed because the local demo data was two weeks
old (no upcoming visit left); two calls used a patient without a phone number and one checked for a
record that unidentified calls do not have. The scenarios were corrected, not the agent.

## Speech, measured the same day with real Sarvam requests

| Speech to text, 15 recorded clips | CER | WER | mean s | p95 s |
|---|---|---|---|---|
| Kannada | 2.5 % | 2.0 % | 0.21 | 0.41 |
| Hindi | 0 % | 0 % | 0.17 | 0.23 |
| English | 1.5 % | 10.7 % | 0.16 | 0.17 |

Emergency words heard in 6 of 6 emergency clips. The clips are few and clean: no accents, noise or
phone lines.

| Text to speech, first audio | sentences | p50 ms | slowest ms |
|---|---|---|---|
| Whole sentence first (before) | 12 | 933 | 1366 |
| Streamed (now) | 12 | 252 | 278 |

In a second run 70 of 71 streamed words were understood by speech recognition, the same as without
streaming.
