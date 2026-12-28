# C-04: No LLM replies after an escalation

**Owner:** Role C (name: Jiten)  **Size:** S  **Needs:** C-00  **Stage:** 1
**Status:** Merged (PR #18; no real voice call yet)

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
- [x] Unit tests: an escalated journey never calls the LLM, on voice and on chat, also with
      `run_safety=False` and after a keypad digit.
- [x] Unit test: after a successful `escalate` proposal, no second LLM round runs.
- [x] Test 07 passes with the new check.
- [x] After staff resolve the escalation, the LLM answers again (unit test).
- [x] `make test` and `make lint` pass.

## Test
```bash
make test
make eval-conversations CASES="06 07"
```

## Notes
- **A second gap, found and fixed here:** a caller who was waiting for the **front desk** and then
  said "chest pain" never reached the duty nurse, because the code saw `ESCALATED` and stopped. The
  nurse is now alerted, once. Asking for a person again no longer opens a second case.
- The keypad prompt after a failed transcript no longer offers a slot to an escalated caller.
- The lines are in `holding_lines.yaml` (`waiting_*`), marked as **demo text**: no clinician has
  approved them, and no Kannada or Hindi speaker has read them yet.
- **28 December: all advice to call 112 is removed** (DECISIONS 45). The next two notes are history.
- **Checked against public guidance instead (27 December), and corrected.** The first version said
  "if it gets worse, call 112". That tells a caller with chest pain to wait, which is wrong:
  [American Heart Association](https://www.heart.org/en/health-topics/heart-attack/warning-signs-of-a-heart-attack):
  "Don't wait to get help if you have any heart attack warning signs."
  [NHS](https://www.nhs.uk/conditions/heart-attack/): call the emergency number for chest pain that
  is tight or spreads, and "do not drive yourself". So the first line now says "do not wait, call 112
  now", and the advice to go to the nearest emergency department is gone.
- The number: 112 is India's single emergency number, and Karnataka's 108 ambulance centre is
  [connected to it](https://www.etvbharat.com/en/state/karnataka-government-on-sunday-launched-state-owned-108-arogya-kavacha-centralised-command-and-control-centre-enn26052503708)
  (May 2026). We found no Indian government text on what to say to a caller with chest pain.
- Test 07 has a third turn, "how long will it take?", to check that no time is promised.
- **Full run, 27 December: 7 of 10** (`evals/results/conversations-2026-12-27.md`). 01 and 03 wait
  for C-05. 05 failed, but not because of this task: see the note in C-08.
- Not tested with a real voice call. The voice path is covered by a unit test.
- `make test` from Git Bash on Windows needs `MSYS_NO_PATHCONV=1`. Without it, Git Bash changes
  `DATA_DIR` and 11 tests fail, also on `main`.
- For Role A: add `waiting_nurse_voice_1` and `_2` to `WARM_LINES` in the agent, so that they play
  at once. They work without it.

## Hand-off
B-07 speaks through the same fixed lines.
