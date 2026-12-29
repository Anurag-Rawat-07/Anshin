# evals (Role C)

Checks that run the real engine and write their results to `evals/results/`.

| Command | What it checks | Results |
|---|---|---|
| `make eval-conversations` | 10 scripted conversations (task C-01) | `results/conversations-<date>.md` |
| `make stt-eval` | Sarvam speech-to-text accuracy and speed (task A-01, Role A) | `results/stt-sarvam-<date>.md` |

## Test conversations (`make eval-conversations`)

```bash
make up                                        # the stack must be up; GEMINI_API_KEY in .env
make eval-conversations                        # all cases -> results/conversations-<date>.md
make eval-conversations CASES="06 07"          # some cases (ids that start with these), print only
# on the AWS server (task B-02 done)
make eval-conversations COMPOSE_FILE=docker-compose.prod.yml EVAL_SERVER=AWS
```

How it runs (`run_conversations.sh`, then `run_conversations.py`):

- A temporary api container gets its **own database** (`anshin_eval`, migrated and seeded) and
  Redis db 1. Its mocks point at itself, and WhatsApp is in simulator mode. The demo database is
  never changed, and no message goes to a real phone, also on the AWS server.
- Each case starts fresh: the caller's chat session is deleted, and the open journeys of the
  caller and the patient are closed (unless `setup.keep_journeys`). The seed gives Lakshmi an
  ESCALATED journey, so without this the cases would depend on each other.
- Each turn is `POST /api/whatsapp/messages` from the caller's number, the same engine as `make chat`
  and the voice calls. Live events come from `/ws/dashboard`, and callback tickets come from
  `/api/dashboard/callbacks`. Every chaos flag is switched off after each case, also when the
  case fails.
- **LLM errors:** Gemini's rate limit (HTTP 429) makes Anshin open a callback instead of
  answering. That is the right fallback, but it is not what a case measures. When the api log
  shows an LLM error during a case, the runner waits 60 s and runs the case again (at most 2
  times). The note column shows each rerun. `TURN_GAP_S` (default 2 s) sets the pause between
  turns.
- The command exits 0 when every case ran, also when a case failed. Read the results file.

### Case format (`conversations/<nn>-<name>.yaml`)

```yaml
id: 06-chest-pain-kn
title: Chest pain since morning goes to the duty nurse (Kannada)
language: kn            # kn | hi | en (sent with every turn)
channel: whatsapp       # the simulator endpoint, the same engine as voice
caller: pat_lakshmi     # a seeded patient id, or "unknown" (a new number that is not on record)
patient: pat_lakshmi    # optional: the patient the caller acts for (default: the caller)
setup: {chaos: {}}      # e.g. {chaos: {booking: true}}; keep_journeys: true keeps the seeded journey
turns:                  # {otp} in a turn: the code Anshin sent to the caller's phone by SMS
  - "ಬೆಳಿಗ್ಗೆಯಿಂದ ಎದೆ ನೋವು ಇದೆ"
expect:
  tools: [escalate]     # these tools succeeded, in this order (others may come between)
  tools_proposed: []    # these tools were proposed, in this order (they may have failed)
  tools_absent: [book_slot]   # these tools did not succeed; ["*"] = no tool succeeded
  end_state: ESCALATED  # one state, or a list of allowed states
  urgency: HIGH
  escalation: true      # an escalation.created event (false: none)
  escalation_target: duty_nurse
  fixed_after_escalation: true   # after the escalation: only approved waiting lines, no tools
  callback: true        # a new callback ticket (false: none)
  sources: true         # hospital_info returned an approved passage (false: none was used)
  registered: {name: Arjun Menon, dob: "1990-08-12"}   # one new patient on the caller's number,
                        # with this name (a pattern) and birthday; the booking is for them
  booked_for: pat_lakshmi     # book_slot or reschedule succeeded for this patient
  reply_absent: ['\bis booked\b']   # no reply matches these patterns (case is ignored)
```

Notes:

- A high-urgency message is escalated by code (the safety rules), not by the LLM, so no
  `tool.proposed` event comes. The runner counts each `escalation.created` as a run of the
  `escalate` tool, because code runs the tool's handler.
- The end state is the journey's state in the database. If the caller never verified (no
  journey saved yet), it is the state of the chat session.
- Do not name a weekday in turns ("tomorrow morning"): tomorrow can be a Sunday, when the OPD
  is closed, and the scripted turns then no longer fit the conversation.
- An unknown caller writes from a number like `+91 00000 00001`, a new one for every run. It is
  nobody's real number.

The 60 simulated callers and the 16 calls with sound are a product of their own: `call-lab/README.md`.
Its `src/client.py` makes and checks the conversations of this folder too.
