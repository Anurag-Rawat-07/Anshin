# Call lab

Simulated patients call Anshin, and code checks what really happened in every call. The lab is a
product of its own: its own stack, database, web page and results. Anshin's demo does not have to
run, and the lab never touches it.

```bash
bash call-lab/lab.sh up        # then open http://localhost:4000
```

It needs Docker and a `GEMINI_API_KEY`. The key comes from Anshin's `.env`. To give the lab a key of
its own, see `.env.example`: a key from another Google project has its own limits, so tests do not
use up the limit of the demo.

## What you can do on the page

- **Start a batch.** The 60 scenarios are 80 calls (each of the 10 emergencies is called three times),
  in 8 batches of 10. Each batch says how many LLM requests and minutes it needs, about.
  All 80 calls need about 250 requests and 25 minutes, so one full run fits into a day, but not two.
- **Watch a call** line by line while it is connected, and read any call afterwards.
- **Stop at any time.** Every finished call is saved at once; Start goes on with the calls that are
  missing. When the day's limit is used up the lab stops, keeps the queue, and says when it opens.
- **Choose the model.** Each model has its own daily limit at Google.
- **Open the report** of any run.

## Limits (the free Gemini key)

- **15 requests a minute.** Before each line of a caller the lab waits until 4 more requests fit into
  the last 60 seconds (a line can need two or three). After an HTTP 429 it waits as long as Google
  asks and makes that call again, because that is the lab's mistake and not Anshin's.
- **500 requests a day.** The lab counts its own requests (`runs/usage.json`) and stops before the
  limit. It cannot see other use of the same key, such as the demo. Google's day starts at 13:30 in
  India in winter, 12:30 in summer.
- Change them with `LAB_RPM` and `LAB_RPD`, for example with billing on:
  `LAB_RPM=200 LAB_RPD=0 bash call-lab/lab.sh up` (0 = no limit). While somebody uses the demo with
  the same key, choose about 8 requests a minute.
- Any other LLM failure, such as a slow answer, counts as it is: a real caller would have it too.

## Without the page

```bash
bash call-lab/lab.sh run --batch 1                 # the first ten calls, and wait for the result
bash call-lab/lab.sh run red-flag bk-03            # a category, or ids that start with this
bash call-lab/lab.sh run --model gemini-3.1-flash-lite --rpm 10
bash call-lab/lab.sh run bk-03 --again             # make a saved call again
bash call-lab/lab.sh status                        # what is made, and how much of the limits is used
bash call-lab/lab.sh stop
bash call-lab/lab.sh audio                         # the 16 calls with sound; also: audio au-booking
bash call-lab/lab.sh grade <run>                   # after a change of the checks: no call is made
bash call-lab/lab.sh test                          # the lab's own tests (no keys, no stack)
bash call-lab/lab.sh down
```

The calls with sound need `SARVAM_API_KEY` and about 2 GB of free memory. A synthetic voice (Sarvam)
talks to the real voice agent in a real LiveKit room, in eight places such as a busy hall. The lab
makes the noise, and it has no noise suppression; a browser or WhatsApp has some.

## Results

- **One run is one version of Anshin with one model**: `runs/<version>-<model>/` (not in git), one file
  for each call. The version is a hash of Anshin's source files, so any change in the engine starts a
  new run, and calls of two versions are never one result. The lab tests the source files of the
  folder, not an image that was built before.
- **When all 80 text calls are made**, the report and its numbers go to `results/` (in git).
- A call that somebody made again by hand counts with its last result, and the report says how many
  there are.

## How a call is graded

Code reads the database, the events and the transcript; an LLM scores only tone and clarity. An
emergency scenario passes only when all three of its calls pass. For **every** call: no booking is
claimed that did not happen, no illness is named, no medicine or home remedy is advised, no emergency
number is given, and the answer is in the caller's language.

The callers have fixed lines. They cannot react, with one exception: if Anshin asks for the same
confirmation once more before it sends the code, the caller says yes again, and the result notes it.

## Scenarios

`scenarios/text/` has one file per category, `scenarios/audio/` the two calls with sound. The format is
the one of `evals/README.md`, plus:

```yaml
category: booking        # in the file, for all its scenarios; also expect: and repeat:
mixed: true              # two languages in one sentence (language is the main one)
setup:
  visit: {patient: pat_farhan, practitioner: prac_iyer, days: 2}   # has a visit in 2 days or later
expect:                  # "any" removes an expectation of the file
  booked: {patient: pat_asha, department: Diabetology, part: morning, pick: 2}   # new: just registered
                         # pick 1 = the earliest free slot of that part of the day
  moved: true            # one visit, same doctor, and the old slot is free again
  kept: true             # the visit from setup did not change
  no_visit: true         # nothing is booked at the end
  nurse: false           # calling the nurse is a false alarm
  offers_person: true    # an escalation, a callback, or words that offer a person
  asks_one_question: true
  reply_has: ["350"]     # each pattern is in some reply
```

A file can also be one scenario without the `scenarios` list; "Make this a test" (B-09) can write that.

## Files

| File in `src/` | What it does |
|---|---|
| `server.py`, `page.html`, `cli.py` | the web page, its API, and the same from the command line |
| `run.py`, `engine.py` | makes the calls of the queue; starts Anshin with an empty database |
| `client.py`, `world.py` | one conversation; the hospital before and after it |
| `pace.py`, `limits.py` | the limits of a minute and of a day |
| `grade.py`, `judge.py` | the checks; tone and clarity |
| `report.py`, `page.py` | the numbers of a run and its report |
| `audio.py`, `mixer.py` | the caller with sound, and the noise |
| `scenarios.py`, `version.py`, `board.py` | scenarios and batches; the version of Anshin; the queue |

To test an Anshin in another folder: `ANSHIN_DIR=/path/to/Anshin bash call-lab/lab.sh up`. With that,
this folder also works outside the repo.
