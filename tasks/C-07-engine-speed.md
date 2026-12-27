# C-07: Faster engine and the choice of LLM

**Owner:** Role C (name: Jiten)  **Size:** M  **Needs:** C-05  **Stage:** 2
**Status:** To do

## Goal
Shorter waits before Anshin answers, measured before and after. The finale target is a median
reply under 1.4 s on the AWS link. This task does the engine's part; streaming speech is Role A's.

## Keys and accounts needed
- `GEMINI_API_KEY` and `SARVAM_API_KEY` in `.env`.

## Files you may edit
- `packages/anshin_core/anshin_core/prompts/builder.py`, `prompts/system.md`, `orchestrator.py`,
  `llm/`, `tests/`.
- Shared: `config.py`, `.env.example`, `docs/DECISIONS.md` (one row for the LLM).
- New: `evals/results/llm-compare-<date>.md`.

## Files you must not touch
- `services/agent/` (Role A), including the reuse of one LLM connection per call. `handle_turn`
  already takes an `llm` argument for it.

## Steps
1. Measure first: time to the first sentence on the 10 test conversations.
2. Load the patient's facts once per caller turn, together. Today `builder.py` loads appointments
   and history again before every LLM round. Load again only after a tool changes something.
3. Ask for a short first sentence, eight words or fewer.
4. Try `sarvam-105b-conversations` through `LLM_PROVIDER=openai_compatible`. Sarvam's docs use the
   header `api-subscription-key`; our client sends `Authorization: Bearer`, so check this first.
   The model may also return two tool calls at once.
5. Run the 10 conversations on both models. Keep the one that books correctly; if both do, keep the
   faster one. Write the numbers in the results file and in `docs/DECISIONS.md`.

## Done when
- [ ] A unit test shows that the facts load once per turn, and again after a booking.
- [ ] The results file has pass rate and time to first sentence, before and after, for both models.
- [ ] The chosen model is the default, and the other one is a settings change.
- [ ] `make test`, `make lint` and `make eval-conversations` pass.

## Test
```bash
make test && make llm-smoke && make eval-conversations
```

## Notes
(Anything that differs.)

## Hand-off
Tell Role A which model is the default. C-09 runs on it.
