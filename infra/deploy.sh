#!/usr/bin/env bash
# Deploy or redeploy Anshin on the server (task B-02). Run it in /opt/anshin:
#   bash infra/deploy.sh
set -euo pipefail
cd "$(dirname "$0")/.."

COMPOSE=(docker compose -f docker-compose.prod.yml)
if [ ! -f .env ]; then
  echo "No .env in $(pwd). Copy it first (infra/AWS.md)." >&2
  exit 1
fi
HOST=$(sed -n 's/^PUBLIC_HOST=//p' .env | tail -n 1 | tr -d "\"' \r")
if [ -z "$HOST" ]; then
  echo "PUBLIC_HOST is not set in .env (the hostname only, no https://)." >&2
  exit 1
fi

echo "== git pull"
[ "${SKIP_PULL:-0}" = 1 ] || git pull --ff-only   # SKIP_PULL=1: deploy the checked-out commit
echo "== build (the first build takes 10-20 minutes)"
"${COMPOSE[@]}" build
echo "== migrate"
"${COMPOSE[@]}" run --rm api alembic upgrade head
echo "== start"
"${COMPOSE[@]}" up -d --remove-orphans
docker image prune -f >/dev/null

echo "== wait for https://$HOST/health"
for _ in $(seq 1 36); do
  if curl -fsS --max-time 5 "https://$HOST/health" 2>/dev/null | grep -q '"ok": *true'; then
    "${COMPOSE[@]}" ps
    echo "Deployed: https://$HOST"
    exit 0
  fi
  sleep 5
done
echo "Not healthy after 3 minutes." >&2
"${COMPOSE[@]}" ps
"${COMPOSE[@]}" logs --tail=80 api caddy
exit 1
