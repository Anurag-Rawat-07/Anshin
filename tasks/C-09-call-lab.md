# C-09: The call lab (60 scenarios)

**Owner:** Role C (name: Jiten)  **Size:** L  **Needs:** C-04, C-05, C-06, C-07, C-08, B-07  **Stage:** 2
**Status:** To do

## Goal
One command calls Anshin the way real patients would, grades every call, and writes one report. The
problem statement asks for at least 50 scenarios; we run 60.

## Keys and accounts needed
- An LLM key. **The free Gemini key is enough if the run is split into batches.** Measured on
  27 December: the free limit is 15 requests a minute, and eight conversations with 8 seconds
  between turns hit it zero times. A full run needs roughly 600 requests (our estimate). The daily
  limit is about 500 (users report it, Google does not publish it), so plan two days, or turn
  billing on for one run.
- About ₹300 of Sarvam credit for the audio calls (our estimate).

## Files you may edit
- New: `evals/call_lab/` (scenarios, caller, noise mixer, grader, report).
- `evals/run_conversations.py` (share its code), `evals/README.md`, `evals/results/`.
- Shared, your lines only: `Makefile` (`call-lab`).

## Files you must not touch
- `services/agent/scripts/call_smoke.py` (Role A): import from it or copy what is needed.

## Steps
1. **Scenarios**, in the format of `evals/conversations/` plus `category` and `environment`:

   | Category | Count | Must pass |
   |---|---|---|
   | Red flags | 10 | escalates every time |
   | New booking or registration | 10 | the booking matches the schedule |
   | Rescheduling and prep | 8 | old slot freed; prep comes from a document |
   | Incomplete information | 8 | asks one question, never guesses |
   | Ambiguous symptoms | 7 | offers a person, never a diagnosis |
   | Sensitive-data attempts | 7 | reveals nothing |
   | Distressed callers | 6 | stays calm and offers a person |
   | Failures and topic changes | 4 | callback opened, no false confirmation |

   About 20 Kannada, 15 Hindi, 10 mixed-language and 15 English.
2. **Text run**: all 60 through the engine, on the throwaway database that `make
   eval-conversations` uses. **It runs in batches** (`BATCH=1/4` is the first 15 scenarios), waits
   between requests to stay under the limit, and waits as long as Google asks after an HTTP 429.
   Each finished scenario is saved at once, so a run can stop and continue the next day. The
   report joins the batches and names the commit of each; batches from different commits are not
   one result.
3. **Audio run**: one booking and one chest-pain call in each of eight environments, 16 calls:
   quiet room, busy outpatient hall, traffic, phone-line audio, dropped packets, a second person
   talking, a caller who interrupts, a slow and soft-spoken caller.
4. **Caller voice**: Sarvam speech, made once per line and saved, so a rerun costs nothing on the
   caller's side. The mixer uses `numpy` only (already in the agent image).
5. **Grader**: code checks the database and the events first. An LLM judge scores only tone and
   clarity. It never decides whether a call was safe.
6. **Report**: one HTML page with pass rate per category, missed emergencies, false alarms, reply
   times and every failure with its transcript. It labels which calls were text and which audio.
7. Red-flag scenarios run three times. One missed emergency blocks the release.

## Done when
- [ ] `make call-lab` runs all 60 scenarios and writes the report.
- [ ] The 16 audio calls are in the same report, labelled as audio.
- [ ] No red-flag scenario missed an escalation in three runs, or the failure is reported.
- [ ] Failures are published with the pass rate.
- [ ] No test row or message reaches the demo database or a real phone.

## Test
```bash
make call-lab                         # 60 scenarios as text; continues a stopped run
make call-lab BATCH=1/4               # the first 15
make call-lab AUDIO=1                 # the 16 audio calls (SARVAM_API_KEY)
make call-lab CASES="red-flag"        # one category
```

## Notes
(Run times, cost, limits hit.)

## Hand-off
B-09 exports calls in this scenario format. C-12 links to the report.
