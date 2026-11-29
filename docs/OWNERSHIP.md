# Ownership

| Path | Owner | Notes |
|---|---|---|
| `packages/anshin_core/` | **Anurag** | Shared engine. Jiten may edit `models.py` together with CONTRACTS.md (same PR, Anurag reviews). |
| `packages/anshin_core/anshin_core/events/outbox.py` → `enqueue` | Jiten | `deliver_pending` is Anurag's |
| `services/agent/` | **Anurag** | voice pipeline |
| `services/safety/` | **Anurag** | e5 safety classifier, emotion2vec (flagged) |
| `services/speech/` | **Anurag** | local faster-whisper STT + MMS-TTS |
| `services/api/app/routers/`, `ws/`, `mocks/`, `db/` | **Jiten** | |
| `services/api/app/routers/whatsapp_sim.py`, `calls.py` (engine wiring) | Jiten + Anurag | Jiten owns the HTTP shape, Anurag the engine call |
| `apps/web/` | **Jiten** | |
| `data/seed/` | Jiten | |
| `data/approved_docs/`, `data/safety/` | Anurag | |
| `docs/CONTRACTS.md` | **both** | the meeting point: change it first, then code |
| `docker-compose.yml`, `Makefile`, `infra/` | both | keep `docker compose up --build` working with no `.env` |

## Markers

- `TODO(anurag)` / `TODO(jiten)`: stubs to fill in. Run `grep -rn "TODO(anurag)"` to list them.

## Branches and PRs

- Branch names: `anurag/<feature>` and `jiten/<feature>` (e.g. `anurag/whisper-partials`, `jiten/nurse-accept`).
- Open PRs into `main`. Keep them small and frequent: a day of work at most.
- Every PR keeps these passing: `make test`, `make lint`, and `docker compose up --build` showing the dashboard with **no `.env`**.
- If a PR changes an event or endpoint shape, it updates `docs/CONTRACTS.md`, `anshin_core/models.py` and `apps/web/lib/types.ts` together.
- Never commit `.env` or real keys. The repo is public.
