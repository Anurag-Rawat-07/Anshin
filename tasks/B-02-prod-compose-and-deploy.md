# B-02: Production compose, deploy script and first deploy

**Owner:** Role B (name: Anurag)  **Size:** M  **Needs:** B-01  **Due:** 18:30 IST
**Status:** To do

## Goal
One command on the server deploys the whole stack behind Caddy HTTPS, and any teammate can
redeploy from `infra/AWS.md`. After this, the dashboard, call page, WhatsApp webhook and patient
app all live on `https://<host>`.

## Keys and accounts needed
- SSH access from B-01.
- The server `.env` (copy from your laptop: `scp -i anshin.pem .env ubuntu@<host>:/opt/anshin/.env`,
  then `chmod 600 .env`). It holds `GEMINI_API_KEY` now, and later `SARVAM_API_KEY` (A-01),
  `LIVEKIT_*` (A-02) and `WHATSAPP_*` (B-03). Redeploy each time one is added.

## Files you may edit
- New: `docker-compose.prod.yml`, `infra/deploy.sh`, `infra/AWS.md`, `infra/caddy/Caddyfile`.
- `.env.example` (new names such as `PUBLIC_HOST`, empty or with a safe default).
- `Makefile` (optional targets like `make deploy`; shared, your lines only).
- `README.md` (a short "Deployed" section; shared).

## Files you must not touch
- `docker-compose.yml` (local dev) except what you agree with Role A for A-01/A-02.
- Application code.

## Steps
1. **`docker-compose.prod.yml`** (a standalone file, run with `-f`):
   - Services: `postgres` (named volume `pgdata`), `redis`, `api`, `safety`, `agent`, `web`,
     `caddy`, and later `wa_call_bridge` (A-03). **No** `speech` and **no** `livekit`.
   - `restart: unless-stopped` on every service; the healthchecks from `docker-compose.yml`.
   - Only Caddy publishes ports (80, 443). `api`, `web`, Postgres and Redis are internal.
   - The agent on the default network (no `network_mode: service:livekit`).
   - `web` build args: `NEXT_PUBLIC_API_URL=https://${PUBLIC_HOST}` and
     `NEXT_PUBLIC_LIVEKIT_URL=${LIVEKIT_URL}` (these are inlined at build time; the browser
     then calls the api on the same origin through Caddy).
   - `api` env: `CORS_ORIGINS=https://${PUBLIC_HOST}`; the `.env` file is read by every Python
     service, as in `docker-compose.yml`.
   - Volumes: `pgdata`, `embed_models` (safety + RAG), `caddy_data`, `caddy_config`.
2. **`infra/caddy/Caddyfile`** for `{$PUBLIC_HOST}`. Check the paths in the code
   (`services/api/app/main.py`, `routers/*.py`, `ws/hub.py`); today they are:
   - to `api:8000`: `/api/*` (includes `/api/livekit/token`), `/webhooks/*`, `/ws/*`, `/health`,
     `/status`, `/docs`, `/openapi.json`, `/mock/*` (so `/docs` "Try it out" works);
   - **never** `/internal/*` (the agent's engine store; answer 404 there);
   - everything else to `web:3000`.
   Caddy proxies WebSockets by itself.
3. **`infra/deploy.sh`** (run on the server in `/opt/anshin`, `set -euo pipefail`):
   `git pull --ff-only` → `docker compose -f docker-compose.prod.yml build` →
   `docker compose -f docker-compose.prod.yml run --rm api alembic upgrade head` (the api also
   migrates on start; this makes a failure visible) → `up -d` → poll
   `https://$PUBLIC_HOST/health` until it returns `{"ok": true}` (give up after 3 minutes and
   print `docker compose ps` and the last api logs).
4. **First deploy** on the server: `bash infra/deploy.sh`. The first start downloads the e5
   embedding model (~470 MB) into `embed_models`.
5. **Finish `infra/AWS.md`**: server facts (region, type, hostname placeholder), how to SSH, how
   to put `.env` on the server, how to deploy (`bash infra/deploy.sh`), logs, restart one service,
   roll back (`git checkout <tag> && bash infra/deploy.sh`), and how to stop the server to save
   credit. A teammate who never saw the server must be able to redeploy from it.
6. Redeploy each time A-01, A-02, A-03, B-03, B-04, B-05 land, and when a key is added.
7. Note in `infra/AWS.md`: `/dev` (failure toggles) is public on this link. That is fine for
   judging; switch every toggle off before a demo.

## Done when
- [ ] `https://<host>/` shows the real dashboard; `https://<host>/health` returns `{"ok": true}`.
- [ ] `https://<host>/status` shows the key status; `https://<host>/internal/engine/…` is 404.
- [ ] The dashboard's live events connect (`wss://<host>/ws/dashboard`).
- [ ] `docker compose -f docker-compose.prod.yml ps` shows every service healthy, and there is no
      `speech` or `livekit` service.
- [ ] A teammate other than you runs `bash infra/deploy.sh` from `infra/AWS.md` successfully.
- [ ] `docker compose -f docker-compose.prod.yml config -q` passes on a laptop with no `.env`.

## Test
```bash
curl -s https://<host>/health
curl -s -o /dev/null -w "%{http_code}\n" https://<host>/internal/engine/x   # 404
ssh -i anshin.pem ubuntu@<host> 'cd /opt/anshin && docker compose -f docker-compose.prod.yml ps'
```

## Notes
(Anything that differs, first-deploy time, memory use from `docker stats`.)

## Hand-off
Tell everyone: the AWS link is live and how to redeploy. Tell Role B (B-03) to register the
webhook, Role A to test calls on the link, Role C that C-03 can start.
