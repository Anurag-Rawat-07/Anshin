---
description: Definition-of-done checks, including a no-.env docker compose boot
---

Run these checks in order. Keep going after a failure so the report is complete. Report **PASS/FAIL per check** in a table at the end, with the relevant output for each failure.

1. `docker compose config -q`
2. `make test`
3. `make lint`
4. **No-.env boot.** If `.env` exists, move it aside first: `mv .env .env.verify-backup`. Never print or read its contents. Then:
   - `docker compose up --build -d`
   - Wait for the healthchecks (up to ~5 min, the first build is slow): `timeout 300 sh -c 'until [ -z "$(docker compose ps --format "{{.Health}}" | grep -v "^healthy$")" ]; do sleep 5; done'`, then show `docker compose ps`.
   - Every service must be `healthy`. The speech service is healthy while its models are still loading. Report `curl -s localhost:8000/status` → `services.speech.status` (`loading` is fine on a first start; say so).
   - `curl -sf localhost:3000 -o /dev/null` (the dashboard; a redirect to /dashboard is fine)
   - `curl -sf localhost:8000/health`
5. **Always restore `.env`**, even if something above failed: `[ -f .env.verify-backup ] && mv .env.verify-backup .env`. Confirm it was restored.

Leave the stack running. Don't fix anything in this command; just report what failed and suggest the next step.
