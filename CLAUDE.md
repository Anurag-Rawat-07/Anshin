# Anshin

Anshin is a multilingual (Kannada, Hindi, English) AI voice receptionist for Indian hospitals. Patients call (in the demo: a browser WebRTC call through LiveKit) or message on WhatsApp (in the demo: a simulated inbox). Anshin verifies them, registers and books them, confirms on WhatsApp, and escalates anything clinical to a duty nurse. Staff watch every call live on a dashboard. This repo is a hackathon prototype built by two developers (anurag, jiten) and will be public.

## The three rules (never break them)

1. **The LLM proposes.** It only produces reply text and tool proposals. It never commits anything.
2. **Code decides.** The journey state machine and the tool guards approve or refuse every proposal, and a refusal's reason goes back to the LLM.
3. **People confirm.** The duty nurse or front desk takes over anything clinical or uncertain. Only staff can leave `ESCALATED`.

## Hard requirements (checked by the judges)

- `docker compose up --build` from the repo root works with **no `.env` file**.
- The web app is served at **http://localhost:3000** and shows the real dashboard.
- The stack boots with **no API keys**. A missing key shows "Key not set: NAME" in the UI. No service may crash or exit because of a missing key.
- Every env var has a safe default in code. When you add an env var, update `.env.example` (placeholder + comment) **in the same commit**.
- Never commit `.env` or real keys. Never read `.env`.

## Stack notes

- Speech is **local**: faster-whisper STT + MMS-TTS in `services/speech` (CPU, models in the `speech_models` volume). Kannada STT uses the Kannada fine-tune `WHISPER_MODEL_KN`; the caller's language is fixed once per call. Check accuracy changes with `make stt-eval`. **Don't add Sarvam or any paid or hosted speech API.**
- Only the LLM needs a key (Gemini through its OpenAI-compatible endpoint by default; `LLM_PROVIDER=openai_compatible` for others).
- Python 3.11, FastAPI, Pydantic v2, SQLAlchemy 2 async + Alembic, httpx. Next.js 14 App Router + TypeScript + Tailwind + shadcn/ui.
- Don't add a dependency outside the agreed stack without a row in `docs/DECISIONS.md` that gives the reason.

## Scope fence

- Build only up to the "When a service fails, the call keeps going" page of the technical deck.
- Everything in `docs/FUTURE_SCOPE.md` is out of scope (Cerbos, RLS, KMS, MFA, hash-chained audit, SIP telephony, AWS, Langfuse/OTel, React Native, the 50-caller test console...). **Don't build it, even if it seems useful.** Mention it instead.

## Commands that exist

```bash
docker compose up --build          # the one command (foreground)
make up                            # build + start detached (prints URLs)
make down                          # stop, keep the DB volume
make clean                         # stop and drop volumes (fresh seed; speech models re-download)
make logs                          # follow all logs   |  docker compose logs -f <service>
make ps                            # service status     |  docker compose ps
make seed                          # re-run the idempotent seed in the api container
make test                          # anshin_core pytest in a clean python:3.11 container
make lint                          # ruff + black --check (Docker), then eslint + prettier --check (apps/web)
make format                        # ruff --fix + black, then prettier --write
make stt-eval                      # STT CER/WER + time per clip (stack up); MODELS="..." LANGS=kn VERBOSE=1
make llm-smoke                     # A0.1: stream a reply + one tool call, or "Key not set: LLM" (stack up)
make mock-smoke                    # J1.1: curl every /mock endpoint (FHIR, ABHA, queue, billing, SMS, paging) + /docs check
make migrate-check                 # J1.2: Alembic upgrade/check/downgrade/upgrade on a throwaway DB
make outbox-smoke                  # J4.2: WhatsApp down -> exactly one SMS fallback; toggle off -> no duplicates
make chat ARGS="--phone 9845045567 --lang kn"   # terminal WhatsApp simulator (same endpoint) + live tool/state events
make engine-e2e E2E_LANG=kn          # tools on real mocks + scripted WhatsApp booking with the real LLM (throwaway DB)
docker compose config -q           # validate compose
docker compose exec api python -m app.db.seed
cd apps/web && npm run lint && npm run typecheck && npm run build
```

Useful URLs: http://localhost:3000 (dashboard), http://localhost:8000/docs (API + mocks), http://localhost:8000/status (keys, service health incl. speech `loading`/`ready`).

New Alembic migration (writes the file into the repo as your user):
```bash
docker compose run --rm --no-deps --user "$(id -u):$(id -g)" \
  -v "$PWD/services/api/app/db/migrations:/app/app/db/migrations" \
  api alembic revision --autogenerate -m "<what changed>"
```

## Ownership

| Folder | Owner |
|---|---|
| `packages/anshin_core/`, `services/agent/`, `services/safety/`, `services/speech/`, `data/approved_docs/`, `data/safety/` | **anurag** |
| `apps/web/`, `services/api/app/routers/`, `services/api/app/mocks/`, `services/api/app/db/`, `services/api/app/ws/`, `data/seed/` | **jiten** |
| `docs/CONTRACTS.md`, `docker-compose.yml`, `Makefile`, `infra/` | both |

- Don't edit the other owner's folders without saying so in the PR description (file + reason).
- Branches: `anurag/<feature>`, `jiten/<feature>`. Small PRs into `main`.
- `TODO(anurag)` / `TODO(jiten)` mark stubs. Fill your own; don't silently take the other person's.

## Contracts

- `docs/CONTRACTS.md` is the source of truth for REST endpoints, WebSocket events, speech service shapes and LiveKit data topics.
- If you change an endpoint or a WebSocket event, update `docs/CONTRACTS.md`, `packages/anshin_core/anshin_core/models.py` and `apps/web/lib/types.ts` **in the same commit**. Use `/sync-contracts` to find drift.

## How to work: docs/PLAN.md

- `docs/PLAN.md` is the task list. Work on **one task at a time, by its ID** (e.g. `A1.2`, `J1.5`).
- Don't start a task whose "Needs" aren't all ticked. Follow the "Order of work" table.
- Loop: plan briefly → implement → verify (definition of done below) → tick the box in PLAN.md → **stop and report**. Don't roll into the next task.
- Don't rewrite or reorder PLAN.md. Only tick boxes, and only when the task's "Done when" check actually passed.
- Commands: `/next-task anurag|jiten`, `/task <ID>`, `/verify`, `/sync-contracts`.

## Definition of done

- `make test` and `make lint` pass.
- `docker compose up --build` with **no `.env`** brings every service to healthy (`/verify` does this and restores `.env`).
- http://localhost:3000 loads, and http://localhost:8000/health returns `{"ok": true}`.
- The task's own "Done when" check passes, and you say how you checked it.
- New env vars are in `.env.example`; changed contracts are synced in all three places.

## Conventions

- Python: type hints, async I/O, every outbound call has a timeout from config (`anshin_core/config.py`), ruff + black (line length 100).
- TypeScript: strict, types only from `apps/web/lib/types.ts`, eslint + prettier.
- Patient-facing text in kn/hi/en. Patient data is masked in the UI; "Reveal (logged)" writes `audit_log`.
- Report results honestly: if a check fails or you skipped it, say so.

More detail lives next to the code: `packages/anshin_core/CLAUDE.md`, `services/*/CLAUDE.md`, `apps/web/CLAUDE.md`, and `docs/ARCHITECTURE.md`, `docs/DECISIONS.md`.
