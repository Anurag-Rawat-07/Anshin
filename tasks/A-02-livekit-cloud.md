# A-02: LiveKit Cloud

**Owner:** Role A (name: Monalisha)  **Size:** S  **Needs:** S-01  **Due:** 18:30 IST
**Status:** To do

## Goal
The agent, the token endpoint, the web call page, the nurse "join call" button and (later) the
WhatsApp bridge all use one LiveKit Cloud project, so calls work from the AWS link without a
self-hosted LiveKit server and its UDP ports.

## Keys and accounts needed
- `LIVEKIT_URL` (`wss://<project>.livekit.cloud`), `LIVEKIT_API_KEY`, `LIVEKIT_API_SECRET`:
  cloud.livekit.io → sign up → create a project → **Settings → API Keys** → create a key (the
  secret shows once). Put them in `.env` on your laptop; Role B puts them in the server `.env`.

## Files you may edit
- `services/agent/` (worker connection; nothing else should need to change).
- Shared, your lines only: `anshin_core/config.py`, `.env.example` (LiveKit comments: Cloud URL,
  dev defaults kept for local), `docs/CONTRACTS.md` + `apps/web/lib/types.ts` + `models.py` if
  the token response changes, `docs/DECISIONS.md` (one row; mark row 1), `docs/ARCHITECTURE.md` and the
  README's Architecture section (LiveKit parts).
- Role B's files, with their review (say so in the PR description):
  `services/api/app/routers/livekit_token.py`, `services/api/app/routers/escalations.py` (the
  staff join response), `services/api/app/routers/status.py` (LiveKit health),
  `apps/web/app/call/page.tsx`, `apps/web/components/StaffCallRoom.tsx` and its caller page,
  `docker-compose.yml` (agent networking).

## Files you must not touch
- `docker-compose.prod.yml` and `infra/` (Role B removes LiveKit there and adds the env).
- `packages/anshin_core/` outside `speech/` and `config.py`.

## Steps
1. Read how the browser gets the URL today: `apps/web/lib/api.ts` uses
   `NEXT_PUBLIC_LIVEKIT_URL`, inlined at **build** time (default `ws://localhost:7880`), and the
   token endpoint returns `url: null` (same for `/escalations/{id}/join`).
2. Make the token endpoint and the staff join endpoint return `url` = the LiveKit URL the
   browser should use (with Cloud, the same `LIVEKIT_URL`; add `LIVEKIT_PUBLIC_URL` only if you
   need a different one for local dev). The call page and the staff call room use `r.url` when
   it is set, else `NEXT_PUBLIC_LIVEKIT_URL`. This avoids a web rebuild when the project
   changes. Update `docs/CONTRACTS.md` ("`url` is always null" is no longer true), `types.ts`
   and `models.py` in the same commit.
3. Agent: it already uses `LIVEKIT_URL`/key/secret from config, and `agent_name=""` means
   automatic dispatch to every new room. Check on LiveKit Cloud that it still joins every room
   (**Sessions** in the Cloud dashboard shows the agent participant).
4. Networking: the agent uses `network_mode: "service:livekit"` only because of the local dev
   server's 127.0.0.1 ICE candidates. With Cloud it needs a normal network. In
   `docker-compose.yml` keep local dev working (the livekit container stays there for laptops
   without Cloud keys). Role B's `docker-compose.prod.yml` has no livekit container and the
   agent on the default network.
5. `/status` "livekit" health: with a `wss://` Cloud URL, check it with the LiveKit server API
   (for example list rooms with the key) instead of an HTTP GET on the dev server.
6. Read the LiveKit Cloud **Build plan** limits (concurrent sessions, agent minutes,
   bandwidth) on the pricing page and write them in "Notes": 10 test calls and the demo must fit.
7. Add a `docs/DECISIONS.md` row: LiveKit Cloud replaces the self-hosted server (why: no UDP
   range or TURN on EC2, the bridge and the agent connect outbound only).
8. `make test`, `make lint`, `cd apps/web && npm run lint && npm run typecheck && npm run build`.

## Done when
- [ ] With Cloud keys in `.env`, a browser call from the laptop reaches the agent and gets a
      reply; the Cloud dashboard shows the room with the caller and the agent.
- [ ] On the AWS link (after B-02 redeploys with the keys), `https://<host>/call` connects to
      LiveKit Cloud and the agent answers.
- [ ] The nurse's "join call" from the dashboard joins the same Cloud room.
- [ ] Without Cloud keys, local `docker compose up --build` still works with the dev container.
- [ ] Contracts are synced in all three places.

## Test
```bash
make up        # with LIVEKIT_* set to the Cloud project in .env
curl -s -X POST localhost:8000/api/livekit/token -H 'Content-Type: application/json' \
  -d '{"lang":"kn"}' | python -m json.tool     # "url" is the wss:// Cloud URL
```
Open http://localhost:3000/call and talk. Then trigger "chest pain since morning" and join from
http://localhost:3000/dashboard/nurse.

## Notes
(Build plan limits, anything that differs from this file.)

## Hand-off
Tell Role B: set `LIVEKIT_URL`, `LIVEKIT_API_KEY`, `LIVEKIT_API_SECRET` in the server `.env` and
redeploy. A-03 (bridge) can start once B-03's webhook is verified.
