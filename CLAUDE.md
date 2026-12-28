# Anshin

Anshin is a multilingual (Kannada, Hindi, English) AI voice receptionist for Indian hospitals. Patients call (a browser WebRTC call through LiveKit, or a WhatsApp voice call through LiveKit's WhatsApp connector) or message on WhatsApp (Meta's Cloud API; a simulated inbox for local development when no token is set). Anshin verifies them, registers and books them, confirms on WhatsApp, and escalates anything clinical to a duty nurse. Staff watch every call live on a dashboard. This repo is a hackathon prototype for CodeRed'26 (Cassette Labs PS 01), built by three people in roles A, B and C, and it is public. The current plan is **`plan.md`** (section 11 is the finale plan), with one file per task in **`tasks/`**.

## The three rules (never break them)

1. **The LLM proposes.** It only produces reply text and tool proposals. It never commits anything.
2. **Code decides.** The journey state machine and the tool guards approve or refuse every proposal, and a refusal's reason goes back to the LLM.
3. **People confirm.** The duty nurse or front desk takes over anything clinical or uncertain. Only staff can leave `ESCALATED`.

## Hard requirements

- `docker compose up --build` from the repo root works for local development, and the web app is served at **http://localhost:3000** with the real dashboard.
- The deployed build runs on one AWS EC2 server behind Caddy HTTPS (`docker-compose.prod.yml`, steps in `infra/AWS.md`).
- Hosted APIs with keys are allowed. Keys live only in `.env` (git-ignored) and on the server. `.env.example` lists names with empty values.
- A missing key shows "Key not set: NAME" in the UI. No service may crash or exit because of a missing key.
- Every env var has a safe default in code. When you add an env var, update `.env.example` (name + comment, secrets empty) **in the same commit**.
- Never commit `.env`, real keys or real phone numbers. Never read `.env`.
- When a task needs a key or an account: stop, tell the user which key, the exact steps to get it, and where it goes (`.env` locally and on the server; the name only in `.env.example`). Then wait.

## Stack notes

- Speech is **Sarvam** (Saaras speech-to-text, Bulbul text-to-speech) behind the interfaces in `packages/anshin_core/anshin_core/speech/`: one STT request per utterance and one TTS request per sentence, so the output filter checks every sentence before it is spoken (no speech-to-speech model). The caller's language is fixed once per call. A voice call needs `SARVAM_API_KEY`; without it calls connect but have no speech. The old local speech service (faster-whisper + SYSPIN) is kept at the git tag `whisper-local`. Check accuracy changes with `make stt-eval`.
- Keys: Gemini for the LLM (OpenAI-compatible endpoint by default; `LLM_PROVIDER=openai_compatible` for others), Sarvam for speech, LiveKit Cloud for calls, Meta's WhatsApp Cloud API for messages and calls. How to get each one: the keys table in `plan.md`.
- Python 3.11, FastAPI, Pydantic v2, SQLAlchemy 2 async + Alembic, httpx. Next.js 14 App Router + TypeScript + Tailwind + shadcn/ui.
- Don't add a dependency outside the agreed stack without a row in `docs/DECISIONS.md` that gives the reason.

## Scope fence

- Build what `plan.md` and `tasks/` list. `plan.md` moves these into scope: one AWS EC2 server (Docker Compose + Caddy; not ECS/EKS/RDS), LiveKit Cloud, Meta's WhatsApp Cloud API (messages, templates, calls through LiveKit's WhatsApp connector), Sarvam speech, the patient app as a PWA, and the finale tasks in section 11, including the call lab (60 simulated-caller scenarios, `call-lab/`).
- Everything else in `docs/FUTURE_SCOPE.md` stays out of scope (Cerbos, RLS, KMS, MFA, hash-chained audit, SIP/Exotel telephony, Langfuse/OTel, React Native...). **Don't build it, even if it seems useful.** Mention it instead.

## Commands that exist

```bash
docker compose up --build          # the one command (foreground)
make up                            # build + start detached (prints URLs)
make down                          # stop, keep the DB volume
make clean                         # stop and drop volumes (fresh seed; the embedding model re-downloads)
make logs                          # follow all logs   |  docker compose logs -f <service>
make ps                            # service status     |  docker compose ps
make seed                          # re-run the idempotent seed in the api container
make test                          # anshin_core pytest in a clean python:3.11 container
make lint                          # ruff + black --check (Docker), then eslint + prettier --check (apps/web)
make format                        # ruff --fix + black, then prettier --write
make stt-eval                      # STT CER/WER + time per clip; needs task A-01 (Sarvam)
make llm-smoke                     # A0.1: stream a reply + one tool call, or "Key not set: LLM" (stack up)
make mock-smoke                    # J1.1: curl every /mock endpoint (FHIR, ABHA, queue, billing, SMS, paging) + /docs check
make migrate-check                 # J1.2: Alembic upgrade/check/downgrade/upgrade on a throwaway DB
make outbox-smoke                  # J4.2: WhatsApp down -> exactly one SMS fallback; toggle off -> no duplicates
make whatsapp-smoke                # B-04, B-05: real WhatsApp messages against a fake Meta (throwaway DB)
make whatsapp-tunnel               # real WhatsApp on your computer: ngrok, Meta's webhook only (docs/WORKSTREAM_A.md)
make ladder-smoke                  # B-07: nurse, backup, urgent callback with real LiveKit participants (throwaway DB)
make pii-smoke                     # patient data is encrypted in the DB, ABHA plugs in (throwaway DB)
make clinic-smoke                  # clinic setup: upload a list of doctors, book with them, go back (throwaway DB)
make race-smoke                    # 40 callers want one slot at the same moment: one visit (throwaway DB)
make call-lab                      # simulated patients call Anshin in batches: http://localhost:4000 (call-lab/README.md)
make test-services                 # agent and api tests with fakes
make chat ARGS="--phone 9845045567 --lang kn"   # terminal WhatsApp simulator (same endpoint) + live tool/state events
make engine-e2e E2E_LANG=kn          # tools on real mocks + scripted WhatsApp booking with the real LLM (throwaway DB)
docker compose config -q           # validate compose
docker compose exec api python -m app.db.seed
cd apps/web && npm run lint && npm run typecheck && npm run build
```

Added by `plan.md` tasks (they exist only after that task is done): `make eval-conversations` (C-01), `docker compose -f docker-compose.prod.yml …` and `bash infra/deploy.sh` on the server (B-02), `make stt-eval` on Sarvam (A-01).

Useful URLs: http://localhost:3000 (dashboard), http://localhost:8000/docs (API + mocks), http://localhost:8000/status (keys, service health). Deployed: `https://<host>` (see `infra/AWS.md`).

New Alembic migration (writes the file into the repo as your user):
```bash
docker compose run --rm --no-deps --user "$(id -u):$(id -g)" \
  -v "$PWD/services/api/app/db/migrations:/app/app/db/migrations" \
  api alembic revision --autogenerate -m "<what changed>"
```

## Ownership

| Role | Name | Folders |
|---|---|---|
| **A** Voice and calls | Monalisha | `packages/anshin_core/anshin_core/speech/`, `services/agent/`, `services/safety/`, `data/eval_audio/`, `data/safety/` |
| **B** Platform and channels | Anurag | `services/api/` (routers, mocks, outbox, db, ws, scripts), `docker-compose*.yml`, `infra/`, `data/seed/`, `apps/web/` except the patient app and PWA files |
| **C** Agent brain, tests and PWA | Jiten | `packages/anshin_core/` outside `speech/` (prompts, tools, journey, identity, safety logic, RAG, LLM, orchestrator, tests), `data/approved_docs/`, `evals/`, `call-lab/` (the call lab, a product of its own), `apps/web/app/patient/`, `apps/web/components/patient/`, `apps/web/lib/patient.ts`, the PWA files (manifest, icons, service worker, offline page), `apps/web/app/try/` (new) |
| **Shared** | all | `docs/CONTRACTS.md` + `anshin_core/models.py` + `apps/web/lib/types.ts` (change together, in one commit that the owners review), `anshin_core/config.py` and `.env.example` (each role adds only its own settings), `Makefile`, `docs/DECISIONS.md`, `README.md`, `CLAUDE.md`, `plan.md` (Status column only) |

- Start every session by saying your role. Edit only your role's folders; ask the owner before you touch theirs, and name the file and the reason in the PR description.
- Branches: one per role and finale stage, `role-<a|b|c>/stage-<n>` (for example `role-b/stage-1`), with one commit per task. PRs into `main`. `git pull --rebase` before you start and before you push. Never `git add .`; stage your own files.
- Stubs are marked `TODO(role-a)`, `TODO(role-b)` or `TODO(role-c)`, by the role that owns the folder. Fill your own; don't silently take another role's.

## Contracts

- `docs/CONTRACTS.md` is the source of truth for REST endpoints, WebSocket events, speech shapes and LiveKit data topics.
- If you change an endpoint or a WebSocket event, update `docs/CONTRACTS.md`, `packages/anshin_core/anshin_core/models.py` and `apps/web/lib/types.ts` **in the same commit**. Before a contract PR, compare the three files for drift.

## How to work: plan.md and tasks/

- `plan.md` has the goals, decisions, roles, task table, timeline, keys and working rules. Each task has a file `tasks/<ID>-<name>.md`.
- A session starts with "I'm Role A. Read plan.md, then do tasks/A-01.md." Do **only** that task and follow its file.
- Don't start a task whose "Needs" are not Done. If you are blocked, use the simulator or a mock, write what you are waiting for in your task file, and tell the owner.
- Loop: plan briefly → implement → verify (definition of done below) → update the Status line in the task file and in `plan.md` → **stop and report**. Don't roll into the next task.
- Don't rewrite or reorder `plan.md`. Only change Status, and mark a task Done only when its "Done when" list actually passed.
- Stuck for 30 minutes? Stop, write down the two options you see, and ask the team; don't change the design alone.
- The repo has no slash commands. `.claude/settings.json` stops AI sessions from reading `.env` and from force-pushing, and formats each edited file.
- The old docs (`docs/PLAN.md`, `docs/HANDOFF.md`, `docs/OWNERSHIP.md`, `docs/DEMO_SCRIPT.md`) and the old slash commands are complete or outdated and removed; git history keeps them.

## Definition of done

- `make test` and `make lint` pass.
- `docker compose up --build` brings every service to healthy locally, and a missing key does not crash any service.
- http://localhost:3000 loads, and http://localhost:8000/health returns `{"ok": true}` (on AWS: `https://<host>/` and `https://<host>/health`).
- The task's own "Done when" list passes (on the AWS server where the task says so), and you say how you checked it.
- New env vars are in `.env.example`; changed contracts are synced in all three places.

## Conventions

- Python: type hints, async I/O, every outbound call has a timeout from config (`anshin_core/config.py`), ruff + black (line length 100).
- TypeScript: strict, types only from `apps/web/lib/types.ts`, eslint + prettier.
- Patient-facing text in kn/hi/en. Patient data is masked in the UI; "Reveal (logged)" writes `audit_log`.
- Report results honestly: if a check fails or you skipped it, say so.

More detail lives next to the code: `packages/anshin_core/CLAUDE.md`, `services/*/CLAUDE.md`, `apps/web/CLAUDE.md`, and `docs/ARCHITECTURE.md`, `docs/DECISIONS.md`.
