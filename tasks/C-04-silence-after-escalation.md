# C-04: No LLM replies after an escalation

**Owner:** Role C (name: Jiten)  **Size:** S  **Needs:** C-00  **Stage:** 1
**Status:** To do

## Goal
Once a call or chat is escalated, the caller hears only fixed, approved lines until a person takes
over. Today the LLM answers the next message: in test 07 it gave its own advice about the chest
pain and promised that someone would join "in one minute".

## Keys and accounts needed
- `GEMINI_API_KEY` in `.env`, for the test run.

## Files you may edit
- `packages/anshin_core/anshin_core/orchestrator.py`, `prompts/holding_lines.yaml`,
  `prompts/per_state/ESCALATED.md`, `packages/anshin_core/tests/`.
- `evals/run_conversations.py`, `evals/README.md`, `evals/conversations/07-*.yaml`.

## Files you must not touch
- `services/agent/` (Role A). The fix must work on voice with no agent change: the agent calls
  `handle_turn` with `run_safety=False`, so the check must not sit inside the safety step.

## Steps
1. In `handle_turn`, after the safety step and before the LLM: if the journey is `ESCALATED`, say a
   fixed line and stop. No LLM call, no tools.
2. When the LLM itself proposes `escalate` and it succeeds, code says the handoff line and ends the
   turn. Today the loop goes back to the LLM.
3. Lines in kn/hi/en in `holding_lines.yaml`: two for voice ("stay on the line") and two for chat,
   used in turn so the caller does not hear the same sentence twice. Never promise a time.
4. Keep what the caller says: the turn stays in the history and the live events, so B-07 can add it
   to the nurse's card.
5. Mark the urgent lines and any emergency number as demo text until a clinician approves them.
6. Eval runner: a new check `fixed_after_escalation: true` (every reply after the escalation is an
   approved line, and no tool runs). Use it in case 07.

## Done when
- [ ] Unit tests: an escalated journey never calls the LLM, on voice and on chat, also with
      `run_safety=False` and after a keypad digit.
- [ ] Unit test: after a successful `escalate` proposal, no second LLM round runs.
- [ ] Test 07 passes with the new check.
- [ ] After staff resolve the escalation, the LLM answers again.
- [ ] `make test` and `make lint` pass.

## Test
```bash
make test
make eval-conversations CASES="06 07"
```

## Notes
(Anything that differs.)

## Hand-off
B-07 speaks through the same fixed lines.
