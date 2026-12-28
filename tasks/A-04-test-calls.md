# A-04: 10 test calls on the AWS link

**Owner:** Role A (name: Monalisha)  **Size:** M  **Needs:** A-01, A-03, B-02  **Due:** 22:30 IST
**Status:** In progress (2026-12-27): scripted rehearsal done, 12 of 13 pass, **0 of the 10 real calls made**.
Real calls: steps in `services/agent/eval/campaign/README.md`

## Goal
Real reply-time numbers and a pass/fail result for 10 calls on the AWS link (5 browser calls and
5 WhatsApp calls, all three languages). This is evidence the judges can check for Round 2.

## Keys and accounts needed
None new. The server must have the Sarvam, LiveKit Cloud, Gemini and WhatsApp keys. Recipient
phones from S-01, on mobile data for the WhatsApp calls.

## Files you may edit
- New: `evals/results/calls-2026-12-12.md` (results only; tell Role C, who owns `evals/`).
- This task file (Status, Notes).

## Files you must not touch
- Code. If a call fails because of a bug, write it down, tell the owner, and go on with the
  next call. Fix it in its own task or PR, then repeat the call.

## Steps
1. Before you start, open `https://<host>/dashboard/latency` and note the current p50/p95, or
   reset the demo data (ask Role B) so the numbers cover only these 10 calls.
2. Make the 10 calls. Use the six-step demo in `plan.md` and the lines in
   `data/eval_audio/*/*.txt`:

   | # | Channel | Lang | Script |
   |---|---|---|---|
   | 1 | Browser | kn | Ravi books Amma's BP check-up |
   | 2 | Browser | hi | Reschedule an existing visit |
   | 3 | Browser | en | New booking, Medicine OPD |
   | 4 | Browser | kn | "Chest pain since morning" → nurse joins |
   | 5 | Browser | en | OPD timings question |
   | 6 | WhatsApp | kn | Ravi books Amma's BP check-up |
   | 7 | WhatsApp | hi | Lakshmi moves her visit |
   | 8 | WhatsApp | en | Token / queue question |
   | 9 | WhatsApp | kn | Chest pain → nurse joins |
   | 10 | WhatsApp | hi | Booking switched off on `/dev` → callback |

3. For each call write: pass/fail against what the script expects (right tool calls, right end
   state, reply language, no false "booked"), turns, the call's p50/p95 reply time from the call
   detail page if shown, and any problem.
4. After the 10 calls, copy the overall **p50 and p95 reply time** from `/dashboard/latency`
   (also `GET /api/dashboard/latency` or the endpoint the page uses) into the results file.
5. Write the table to `evals/results/calls-2026-12-12.md`: date, server, models (STT, TTS,
   LLM), the 10 rows, the overall p50/p95 and the budget (1.5 s), and the failures with their
   cause. Report the real numbers, also when they miss the budget.

## Done when
- [ ] 10 calls are made on the AWS link: 5 browser and 5 WhatsApp, with kn, hi and en in each.
- [ ] `evals/results/calls-2026-12-12.md` has all 10 rows with pass/fail and the overall p50
      and p95 from `/dashboard/latency`.
- [ ] Every failure has an owner and a note.

## Test
Open the results file on GitHub and check it against `/dashboard/latency` on the AWS link.

## Hand-off
Tell Role C (Try page and README link to the results) and the team (S-02 uses the numbers).
