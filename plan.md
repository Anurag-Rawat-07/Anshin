# Anshin: Round 2 build plan (Saturday 12 December 2026)

> **Finale (from 27 December 2026): start at [section 11](#11-finale-plan-from-27-december-2026).**
> Sections 1, 4, 5, 7 and 8 describe Round 2. The decisions, roles and working rules still apply.

CodeRed'26, Cassette Labs PS 01. Round 2 (online judging) is on 13–14 December 2026.
Tonight the build must be live on AWS by about **23:00 IST**.

Start a session with: **"I'm Role A. Read plan.md, then do tasks/A-01.md."** Do only that
task, follow its file, and stop when its "Done when" list is true.

---

## 1. Tonight's goals (all must work on AWS)

1. **WhatsApp messages, both ways, on Meta's real Cloud API.** A booking confirmation reaches a
   real phone. A patient's WhatsApp message reaches the same journey and gets a reply.
2. **WhatsApp voice calls reach the agent.** A patient calls the WhatsApp test number from their
   phone and talks to Anshin, through LiveKit's WhatsApp connector (changed on 27 December; see
   N13. The Round 2 plan was a bridge of our own).
3. **Speech on Sarvam.** Saaras speech-to-text and Bulbul text-to-speech replace local Whisper
   and SYSPIN. The local speech service and its models leave the stack.
4. **The patient app (`/patient`) is a PWA.** Installable on Android and iPhone, with an offline
   app shell.
5. **Deployed on AWS.** One EC2 server in Mumbai with an HTTPS link that judges can open.
6. **Evidence for Round 2.** 10 test calls on the AWS link (reply-time numbers) and 10 scripted
   test conversations with a pass/fail table.

## 2. Decisions already made (don't reopen)

- **Speech: Sarvam.** Gemini (OpenAI-compatible endpoint) stays the LLM. The output filter must
  still check every sentence before it is spoken, so no speech-to-speech model.
- **WhatsApp calls: LiveKit's WhatsApp connector** (changed on 27 December, N13; it replaces the
  planned bridge `services/wa_call_bridge/`, which was never built).
  The agent stays unchanged: to it, a WhatsApp caller is one more participant in a room.
- **LiveKit Cloud** (free Build plan) replaces the self-hosted LiveKit container.
- **PWA: the patient app only.**
- **Hosting: AWS EC2 t3a.large** (2 vCPU, 8 GB) in ap-south-1 (Mumbai), Docker Compose, Caddy for
  HTTPS. New AWS account on the Free plan with $100 credits. (See note N1: if the Free plan
  refuses t3a.large, use m7i-flex.large, which has the same size.)
- **API keys are allowed.** The old rules "boots with no keys" and "no paid or hosted speech
  API" came from a different hackathon and are removed.
- **Keep:** the safety classifier (multilingual-e5-small, CPU) and the RAG embeddings; the three
  rules (the LLM proposes, code decides, people confirm); the guards, state machine, output
  filter and failure switches; the WhatsApp simulator for local development when no token is
  set.

## 3. Roles

Each role owns its folders. Edit only your own folders; ask the owner before you touch theirs.
Shared files change in one commit that the owners review.

| Role | Name | Owns |
|---|---|---|
| **A** Voice and calls | Monalisha | `packages/anshin_core/anshin_core/speech/`, `services/agent/`, `services/safety/`, `data/eval_audio/`, `data/safety/` |
| **B** Platform and channels | Anurag | `services/api/` (routers, mocks, outbox, db, ws, scripts), `docker-compose*.yml`, `infra/`, `data/seed/`, `apps/web/` except the patient app and PWA files |
| **C** Agent brain, tests and PWA | Jiten | `packages/anshin_core/` outside `speech/` (prompts, tools, journey, identity, safety logic, RAG, LLM, orchestrator, tests), `data/approved_docs/`, `evals/` (with the call lab, `evals/call_lab/`), `apps/web/app/patient/`, `apps/web/components/patient/`, `apps/web/lib/patient.ts`, the PWA files (manifest, icons, service worker, offline page), `apps/web/app/try/` (new) |
| **Shared** | all | `docs/CONTRACTS.md` + `anshin_core/models.py` + `apps/web/lib/types.ts` (change together), `anshin_core/config.py` and `.env.example` (each role adds only its own settings), `Makefile`, `docs/DECISIONS.md`, `README.md`, `CLAUDE.md`, `plan.md` (Status column only) |

## 4. Tasks

One file per task in `tasks/`. Update the Status here and in the task file when you start and
when you finish.

| ID | Owner | Task | Needs | Due (IST) | Status |
|---|---|---|---|---|---|
| [S-01](tasks/S-01-accounts-and-keys.md) | All | Accounts and keys; agree the 5 WhatsApp test numbers | — | 15:30 | To do |
| [A-01](tasks/A-01-sarvam-speech.md) | A | Sarvam STT + TTS behind the speech interfaces; Sarvam in `make stt-eval` (the tag and the removal of the local service were done on 12 Dec) | S-01 | 17:30 | In review |
| [A-02](tasks/A-02-livekit-cloud.md) | A | LiveKit Cloud for the agent, token endpoint and web call page; drop the LiveKit container | S-01 | 18:30 | In review |
| [A-03](tasks/A-03-whatsapp-call-bridge.md) | A | WhatsApp calls through LiveKit's connector: connect webhook → `accept_whatsapp_call` → the agent in the room → disconnect (N13) | A-02, B-03, B-02 | 21:30 | In progress |
| [A-04](tasks/A-04-test-calls.md) | A | 10 test calls on the AWS link (5 browser, 5 WhatsApp); results table | A-01, A-03, B-02 | 22:30 | In progress |
| [B-01](tasks/B-01-aws-server.md) | B | AWS: budget alert, security group, EC2 in Mumbai with Docker, Elastic IP, DuckDNS hostname, Caddy HTTPS | S-01 | 17:00 | To do |
| [B-02](tasks/B-02-prod-compose-and-deploy.md) | B | `docker-compose.prod.yml` + `infra/deploy.sh` + `infra/AWS.md`; first deploy; health green | B-01 | 18:30 | To do |
| [B-03](tasks/B-03-meta-app-and-webhook.md) | B | Meta app and test number; webhook (verify, signature); routes messages, statuses, calls; calling on; `calls` field subscribed | B-02 | 19:30 | In progress |
| [B-04](tasks/B-04-whatsapp-send.md) | B | WhatsApp send: outbox → Cloud API (text in 24 h, template outside); status webhooks; SMS fallback; template submitted | B-03 | 21:00 | In review |
| [B-05](tasks/B-05-whatsapp-receive.md) | B | WhatsApp receive: inbound message → identity → engine → reply, deduped | B-04 | 22:00 | In review |
| [C-01](tasks/C-01-test-conversations.md) | C | 10 test conversations + `make eval-conversations` + results table | — | 22:30 | In progress |
| [C-02](tasks/C-02-patient-pwa.md) | C | Patient app PWA: manifest, icons, service worker, offline page, iPhone guidance | — | 19:30 | In progress |
| [C-03](tasks/C-03-try-page.md) | C | "Try it" page for judges (`/try` + README section) | B-02, B-04 | 22:00 | To do |
| [S-02](tasks/S-02-final-check.md) | All | Final check on AWS: six-step demo end to end; backup video; tag `round-2` | all above | 23:30 | To do |

## 5. Timeline for tonight (IST)

| By | Role A | Role B | Role C |
|---|---|---|---|
| 15:30 | S-01 keys; start A-01 | S-01 keys; B-01 server | Start C-01 cases |
| 17:30 | A-01 done; A-02 | B-02 first deploy; start B-03 | C-02 PWA |
| 19:30 | A-03 first audio both ways | B-03 webhook verified; B-04 | C-01 runner and results |
| 21:30 | A-03 working on a real phone; A-04 test calls | B-05; redeploy | C-03 try page; rerun C-01 on AWS |
| 22:30 | S-02 together: six-step demo on AWS, backup video | | |
| 23:30 | Freeze; tag `round-2` | | |

## 6. Keys and accounts

Ask when a task needs a key. Never write a key into a file that git tracks, a log, a commit
message or a task file. Keys go in `.env` (git-ignored) on each laptop and on the server.
`.env.example` lists the names with empty values.

Steps checked against the providers' pages on 12 Dec 2026. Where a page did not say, the step
says "check".

| Key | Used by | First needed by | How to get it |
|---|---|---|---|
| `GEMINI_API_KEY` | LLM | Role C (C-01), then all | aistudio.google.com → sign in → **Get API key** → **Create API key** → copy. |
| `SARVAM_API_KEY` | Speech (STT + TTS) | Role A (A-01) | dashboard.sarvam.ai → sign up → **API Keys** → create a key → copy. New accounts get a free starter credit (the prompt says ₹100; the docs pages did not state the amount: check on the dashboard). |
| `LIVEKIT_URL`, `LIVEKIT_API_KEY`, `LIVEKIT_API_SECRET` | Calls (agent, token endpoint, bridge, web) | Role A (A-02) | cloud.livekit.io → sign up → create a project (pick an India region if offered) → **Settings → API Keys** → create a key. Copy the `wss://<project>.livekit.cloud` URL, the key and the secret (the secret shows once). |
| `WHATSAPP_TOKEN`, `WHATSAPP_PHONE_NUMBER_ID`, `WHATSAPP_VERIFY_TOKEN`, `WHATSAPP_APP_SECRET` | WhatsApp messages and calls | Role B (B-03) | developers.facebook.com → **My Apps → Create app** (Business; WhatsApp use case) → add **WhatsApp** → **API Setup**: test number, **Phone number ID**, temporary token (expires after about 24 h). **App settings → Basic → App secret → Show**. Long-lived token: business.facebook.com → **Settings → Users → System users** → add an Admin system user → **Assign assets** (the app and the WhatsApp account, full control) → **Generate token** with `whatsapp_business_messaging` and `whatsapp_business_management`. `WHATSAPP_VERIFY_TOKEN` is any random string we choose (`openssl rand -hex 16`). |
| AWS console login, EC2 key pair (`.pem`) | Server | Role B (B-01) | The team's new AWS account. **EC2 → Key pairs → Create key pair** (ED25519, `.pem`). Keep the `.pem` outside the repo (`chmod 400`). |
| `DUCKDNS_TOKEN` (optional) | HTTPS hostname | Role B (B-01) | duckdns.org → sign in → add a subdomain → set it to the Elastic IP. The token shows at the top of the page. Only needed to update the IP from a script. |
| `DEMO_PHONE_MAP` (private, not a key) | Seed: maps demo patients to the team's real phones | Role B (B-04) | Agreed in S-01. Real phone numbers go only in `.env`, never in git (the repo is public). |

Settings that are not secrets (for example `SPEECH_PROVIDER`, `WHATSAPP_GRAPH_VERSION`,
`PUBLIC_HOST`) are added to `.env.example` with a default, by the task that adds them.

## 7. The six-step demo (S-02)

1. A son calls in **Kannada on WhatsApp** and books a BP check-up for his mother.
2. The **confirmation arrives on WhatsApp**.
3. She messages in **Hindi** to move the visit, and Anshin already knows her.
4. **"Chest pain since morning"** stops the call, and the nurse joins from the dashboard.
5. The **booking service is switched off on `/dev`**, and Anshin opens a callback instead.
6. The **patient PWA shows the token**.

## 8. If late

- WhatsApp calls (A-03) are the riskiest. Keep the **browser call working on AWS** as the backup
  for step 1, and record the backup video with whichever works.
- **Never cut:** real WhatsApp messages, Sarvam speech, the AWS link, the chest-pain handoff,
  the test results.

## 9. How to start a session

```
I'm Role A. Read plan.md, then do tasks/A-01.md.
```

The session reads `plan.md`, `CLAUDE.md` and the task file, does only that task, and stops when
its "Done when" list is true.

## 10. Working rules

- Start every session by saying your role; edit only your role's folders.
- `git pull --rebase` before you start and before you push. Branch `role-<a|b|c>/<task-id>`
  (for example `role-b/b-03`), small pull requests into `main`, and never `git add .` (stage
  your own files).
- Run `make test` before every push. Don't break the six-step demo.
- Blocked by someone else's task? Use the simulator or a mock, write what you are waiting for in
  your task file, and tell the owner.
- Stuck for 30 minutes? Stop, write down the two options you see, and ask the team; don't change
  the design alone.
- Update the Status line in your task file and in `plan.md` when you start and when you finish.

## 11. Finale plan (from 27 December 2026)

The claim that judges can test: **no urgent caller is ever dropped, and 60 hard test calls back it
up.** Work from the top. One task = one file in `tasks/`. From stage 1, **one branch per role and stage**
(`role-b/stage-1`, `role-c/stage-1`): a branch that needs the other role's work starts from it or
merges it, and each stage ends with one pull request per role. After each
task the session stops and reports, and Jiten commits and merges.

| Order | ID | Owner | Task | Needs | Status |
|---|---|---|---|---|---|
| 0 | [C-00](tasks/C-00-finale-setup.md) | C | Finale setup: scope, task files, tag `finale-start` | — | Merged (deploy at the end) |
| 1 | [C-04](tasks/C-04-silence-after-escalation.md) | C | No LLM replies after an escalation | C-00 | Merged |
| 2 | [B-06](tasks/B-06-patient-mock-and-unknown-callers.md) | B | FHIR `POST /Patient` mock; chats from unknown numbers | C-00 | Merged |
| 3 | [C-05](tasks/C-05-register-patient.md) | C | `register_patient` tool with a forced read-back | B-06 | Merged |
| 4 | [B-07](tasks/B-07-handoff-ladder.md) | B | Handoff ladder: nurse, backup, urgent callback | C-04 | Merged |
| 5 | [B-03](tasks/B-03-meta-app-and-webhook.md), [B-04](tasks/B-04-whatsapp-send.md), [B-05](tasks/B-05-whatsapp-receive.md) | B | WhatsApp webhook, send and receive on Meta's real API | Meta keys | Merged. On a real phone: calls and incoming messages work; Meta does not deliver our replies yet (its account check) |
| 6 | [C-06](tasks/C-06-report-status-and-bill.md) | C | Report-status and bill-estimate tools | C-04 | In review |
| 7 | [C-07](tasks/C-07-engine-speed.md) | C | Faster engine; Sarvam's LLM against Gemini | C-05 | To do |
| 8 | [C-08](tasks/C-08-approved-documents.md) | C | Ten approved documents instead of three | — | To do |
| 9 | [C-09](tasks/C-09-call-lab.md) | C | Call lab: 60 scenarios, 16 as noisy audio calls | C-04 to C-08, B-07 | In progress |
| 10 | [B-08](tasks/B-08-review-page.md) | B | Call and handoff review page | B-07 | To do |
| 11 | [B-09](tasks/B-09-make-this-a-test.md) | B | "Make this a test" button | B-08, C-09 | To do |
| 12 | [B-10](tasks/B-10-nurse-briefing.md) | B | Nurse briefing before the microphone opens | B-07 | To do |
| 13 | [B-11](tasks/B-11-family-joins-the-call.md), [C-10](tasks/C-10-question-for-the-doctor.md) | B, C | The son joins the live call; questions for the doctor | B-04, B-07 | To do |
| 14 | [C-11](tasks/C-11-message-fixes.md) | C | Messages that put the key fact first | B-04, B-07 | To do |
| 15 | [B-12](tasks/B-12-phone-lines-page.md) | B | Phone lines page | B-07 | To do |
| 16 | [C-03](tasks/C-03-try-page.md), [C-01](tasks/C-01-test-conversations.md), [C-02](tasks/C-02-patient-pwa.md) | C | Try page; test run on AWS; real-phone checks | B-04, server access | To do |
| 17 | [C-12](tasks/C-12-evaluation-and-brief.md), then [S-02](tasks/S-02-final-check.md) | C, all | Evaluation report, diagram, brief; freeze and rehearse | C-09 | To do |

**If late, cut in this order:** B-12, B-10, C-08 (what is left of it), C-11, C-10, B-09.
**Never cut:** C-05, B-07, C-04, and the 60 scenarios in C-09.

**Changes needed in the agent (`services/agent/`, Role A).** Who makes them is not decided yet. The
tasks above are built so that they work without them, except where this list says so.

1. Connect a WhatsApp call to the agent (A-03). Without it, only browser calls work.
2. Say the "still trying the nurse" line every 10 seconds, when the api asks for it (B-07). *Done.*
3. Save each call's audio on two channels and send it to the api (B-08). Without it, no playback and
   no voice clip for the doctor.
4. Stop talking when a `family-` participant joins (B-11).
5. Create one LLM client per call and pass it to `handle_turn` (C-07).

**Finale demo:**

1. A caller books in Kannada, then mentions chest pain. The nurse does not answer. The son joins
   from his phone while the backup is rung. The backup hears the briefing and joins.
2. An unknown caller registers and books. The confirmation arrives on WhatsApp.
3. A returning patient reschedules in Hindi and asks how to prepare. The answer shows its document.
4. The booking system is switched off in the middle of a call. Anshin opens a callback and does not
   claim a booking.
5. The call lab report: one noisy call, and one honest failure turned into a test.
6. A judge calls and tries to break it.

---

## Notes from the planning run (12 Dec)

Places where the code or the current docs differ from the planning prompt, and what the tasks
do about it.

- **N1. AWS Free plan and t3a.large.** AWS says Free-plan accounts "don't include access to AWS
  services and features that could possibly deplete your credits". The free-tier-eligible
  list is t3.micro, t3.small, t4g.micro, t4g.small, t8i.micro, t8i.small, t9g.micro, t9g.small,
  c7i-flex.large, m7i-flex.large. The pages do not say whether t3a.large is blocked. B-01:
  try t3a.large; if AWS refuses it, use **m7i-flex.large** (2 vCPU, 8 GiB, free-tier
  eligible). Do not upgrade to the Paid plan without the team. AWS Budgets on the Free plan is
  not confirmed; the Free plan also sends credit-balance emails.
- **N2. Sarvam models.** The docs now name `saaras:v4` as the default STT model (`saaras:v3` is
  legacy) and `bulbul:v4-flash` as the recommended TTS model (`bulbul:v3` is the API default).
  The TTS field is `language_code`, not `target_language_code`. A-01 uses `saaras:v4` and
  `bulbul:v3` (as decided), both set in config, and compares `bulbul:v4-flash` if time allows.
  The STT REST request takes at most 30 s of audio.
- **N3. Meta calling.** The answer window is "about 30 to 60 seconds" after the connect webhook.
  Meta uses ICE-lite, so the bridge must take the ICE **controlling** role. Opus runs at
  48000 Hz. SDP lines end with CRLF. Accept must use the same SDP answer as pre_accept. The
  docs examples show no Graph API version (the minimum for calling is v17.0): use the version
  in the API Setup page's sample request, in `WHATSAPP_GRAPH_VERSION`. The docs did not
  mention the 2,000-recipient limit; the FAQ says a credit line (payment method) on the
  WhatsApp account may be needed. B-03 checks both.
- **N4. Keypad on WhatsApp calls.** The bridge does not forward DTMF, so the keypad language menu
  and the keypad fallback (after STT fails) do not work on a WhatsApp call. A-03: skip the menu
  (lock the language from the first utterance) and open a callback instead of the keypad.
- **N5. Nurse handoff on a WhatsApp call.** The bridge must send **every** audio track in the room
  (agent and staff) to the caller, not only the agent's, or the nurse is silent in step 4.
- **N6. No registration tool.** There is no `register_patient` tool and no FHIR `POST /Patient`
  mock. Test cases 1 and 3 ("new patient registers and books") cannot pass today. C-01 writes
  them as specified and marks them as a known gap; the team decides whether C adds the tool
  (and B the mock) or the cases change.
- **N7. `docs/CONTRACTS.md` and `docs/FUTURE_SCOPE.md` exist** (the prompt said they were
  missing). `FUTURE_SCOPE.md` no longer lists the one-server AWS deployment, LiveKit Cloud or
  WhatsApp templates as future work. The old docs (`docs/PLAN.md`, `HANDOFF.md`,
  `OWNERSHIP.md`, `DEMO_SCRIPT.md`) are removed; git history keeps them. `docs/ARCHITECTURE.md`
  and the README's Architecture section hold the same text: change both together.
- **N8. Real phone numbers.** Seeded patients have fake numbers. For real WhatsApp, demo patients
  (Ravi the son, Lakshmi the mother) must map to real team phones at seed time from
  `DEMO_PHONE_MAP` in `.env` (B-04), never committed.
- **N9. WhatsApp test number limits.** Only the 5 numbers on the recipient list can message or
  call it. Judges cannot try WhatsApp from their own phones unless we add them. S-01 keeps
  2 slots free; C-03 says this on the Try page.
- **N10. Cost of live captions.** The agent re-transcribes the growing buffer about every second
  for captions. On Sarvam each of those is a paid request. A-01 turns partials off (or slows
  them) for Sarvam.
- **N11. Old task tooling.** The old phase plan (`docs/PLAN.md`) and the old slash commands are
  removed (git history keeps them). Start a task with the sentence in section 9.
  `.claude/settings.json` stays: it stops AI sessions from reading `.env` and from force-pushing.
- **N12. Done early (12 Dec, asked for by the team).** The git tag `whisper-local` is pushed. The
  local speech service, its `speech_models` volume and env vars, the unused IndicBERT code
  and `vercel.json` are removed. Calls have no speech until A-01 lands. The Vercel project
  is still connected to the GitHub repo; its owner disconnects it in the Vercel dashboard.
- **N13. WhatsApp calls use LiveKit's connector (27 December).** It replaces the bridge in section 2
  and in A-03, and N3, N4 and N5 no longer describe our own code. The installed `livekit-api` 1.2.3
  has `accept_whatsapp_call` and `disconnect_whatsapp_call`, so there is no new dependency. Still to
  check, in this order: that our LiveKit project may use the connector (it is in beta, and some
  projects were refused); that the caller hears **every** person in the room, not only the agent;
  and how the keypad menu behaves on a WhatsApp call. If UDP 32768–60999 was opened on the server
  for the bridge (B-01), it can be closed again.
