# Test calls (task A-04)

`calls.yaml` holds the ten A-04 calls and three extra failure checks. Two ways to use it:

| | Who speaks | Proves |
|---|---|---|
| **Scripted** (`run_calls.sh`) | Sarvam's voice, played into a real LiveKit room | our agent, engine, speech services and handoff work together |
| **Real** (below) | a person with a phone or a browser | that patients can call. **Only these count for A-04.** |

A scripted "WhatsApp" call joins the room the way LiveKit's connector would. Meta, the phone
network and the connector are not in it.

## Scripted calls

```bash
bash services/agent/eval/campaign/run_calls.sh          # all 13, about 25 minutes
bash services/agent/eval/campaign/run_calls.sh 1 4 x2   # some of them
# on the server, put COMPOSE_FILE=docker-compose.prod.yml in front
```

Uses a little Sarvam credit and Gemini quota, and adds test bookings and tickets to the demo
data. Patients' open journeys are put aside for the test and restored at the end; nothing is
deleted. Reports go to `out/<time>/` (not in git).

## Real calls

### Before you start

1. The server has its keys and `docker compose exec -T api python - < services/api/scripts/whatsapp_ready.py`
   shows nothing MISSING (needed for calls 6 to 10).
2. **Only one agent** runs on the LiveKit project. Stop it on every laptop: `docker compose stop agent`.
3. **Fresh demo data.** The seed writes dates relative to the day it first ran and never moves them.
   After a few days Farhan has no upcoming visit, and calls 2 and 7 cannot work. Role B resets the
   server's demo data (this deletes the old demo data).
4. Lakshmi's demo case is with the nurse from the start, so nothing can be booked for her. Resolve
   it with "close" on the dashboard's Escalations page before calls 1 and 6.
5. The caller ID decides who Anshin thinks is calling. In the browser, pick the demo patient on the
   call page. A WhatsApp call shows the tester's own number, which is no demo patient: Role B has to
   put the tester's number on the demo patient **on the server only**, never in git.
6. A quiet room, the phone on mobile data, a second person as the nurse for calls 4 and 9.

### The ten calls

Wait until Anshin has finished before you answer, except where it says to interrupt.

| # | Where | Language | Caller | Say |
|---|---|---|---|---|
| 1 | Browser | kn | Ravi | Book Amma's BP check-up; her birth date is 14 March 1962; Dr Ananya Rao, first morning time; take the first one offered |
| 2 | Browser | hi | Farhan | Move my diabetes follow-up; born 23 November 1981; the day after what is offered, morning; the first one |
| 3 | Browser | en | Ravi | A general medicine appointment for myself; born 2 July 1988. **Interrupt** while Anshin speaks: "tomorrow or any day after, in the morning" |
| 4 | Browser | kn | Lakshmi | "Chest pain since morning". The nurse joins from the dashboard |
| 5 | Browser | en, then hi | Asha | Timings of the medicine OPD? Press 2. Ask in Hindi if it is open on Sunday |
| 6 | WhatsApp | kn | Ravi | As call 1 |
| 7 | WhatsApp | hi | Farhan | As call 2 |
| 8 | WhatsApp | en | Asha | Which token is being seen now, and when is my turn? Born 9 January 1997 |
| 9 | WhatsApp | kn | Lakshmi | As call 4 |
| 10 | WhatsApp | hi | Ravi | Switch "booking" off on `/dev` first. Ask for a general medicine appointment. Switch it on again afterwards |

A demo patient can have only one tester's number at a time, so swap it between calls 6 and 9.

### In every call, write down

- Seconds from dialling to the first word.
- Was every answer understood, and was it right? Any silence over 4 seconds?
- Call 3: did Anshin stop at once when interrupted?
- Calls 4 and 9: the nurse reads four random digits, the caller writes them down; then the other way
  round. "The nurse is in the room" is not a pass. Anshin must stay silent.
- After hanging up: did the call end on the dashboard?

### Results

On the server, from the repo (`-f docker-compose.prod.yml` after `docker compose` there):

```bash
docker compose run --rm --no-deps -v "$PWD/services/agent/eval:/app/eval:ro" --entrypoint python \
  agent eval/campaign/check_calls.py --recent
docker compose run --rm --no-deps -v "$PWD/services/agent/eval:/app/eval:ro" --entrypoint python \
  agent eval/campaign/check_calls.py --real 1=<call id> 2=<call id>
```

The second command checks what the server recorded: the right actions, the end state, the language,
no "booked" without a booking, and reply times. Whether people heard each other is yours to fill
in. A caller who was never identified leaves no transcript, so call 5 may have to be judged by ear.
Save the report as `evals/results/calls-<date>.md`, with its misses.
