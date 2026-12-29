#!/usr/bin/env bash
# The handoff ladder (B-07) end to end: the real api, database and LiveKit server, with real
# participants in the calls and short times. A throwaway api with its own database
# (anshin_ladder) and Redis db 3; the demo database is never touched. No keys, no LLM, no agent.
#   bash services/api/scripts/ladder_smoke.sh
set -euo pipefail

DB=anshin_ladder
API=anshin-ladder-api
PSQL=(docker compose exec -T postgres psql -U anshin -v ON_ERROR_STOP=1)
clean() {
  docker rm -f "$API" >/dev/null 2>&1 || true
  "${PSQL[@]}" -d anshin -qc "DROP DATABASE IF EXISTS $DB WITH (FORCE)" >/dev/null 2>&1 || true
}
trap clean EXIT

clean
docker compose up -d --wait livekit >/dev/null 2>&1
"${PSQL[@]}" -d anshin -qc "CREATE DATABASE $DB"
docker compose exec -T redis redis-cli -n 3 flushdb >/dev/null

SELF=http://localhost:8000
LIVEKIT=(-e LIVEKIT_URL=ws://livekit:7880 -e LIVEKIT_API_KEY=devkey -e LIVEKIT_API_SECRET=secret)
docker compose run -d --no-deps --name "$API" "${LIVEKIT[@]}" \
  -e "DATABASE_URL=postgresql+asyncpg://anshin:anshin@postgres:5432/$DB" \
  -e "REDIS_URL=redis://redis:6379/3" \
  -e "FHIR_BASE_URL=$SELF/mock/fhir" -e "ABHA_BASE_URL=$SELF/mock/abha" \
  -e "QUEUE_BASE_URL=$SELF/mock/queue" -e "SMS_BASE_URL=$SELF/mock/sms" \
  -e "BILLING_BASE_URL=$SELF/mock/billing" -e "PAGING_BASE_URL=$SELF/mock/paging" -e "JOURNEY_SCHEDULER_ENABLED=false" \
  -e "GEMINI_API_KEY=" -e "OPENAI_COMPATIBLE_API_KEY=" -e "DEMO_SCRIPT=true" \
  -e "WHATSAPP_TOKEN=" -e "WHATSAPP_CONNECTOR_ENABLED=false" \
  -e "HANDOFF_BACKUP_S=3" -e "HANDOFF_CALLBACK_S=6" \
  -e "HANDOFF_REPEAT_S=3" -e "HANDOFF_GRACE_S=3" \
  --entrypoint sh api -c "
    set -e
    alembic upgrade head >/dev/null 2>&1
    python -m app.db.seed >/dev/null
    exec uvicorn app.main:app --host 0.0.0.0 --port 8000
  " >/dev/null

check() {
  docker compose run --rm --no-deps -T "${LIVEKIT[@]}" -e "API=http://$API:8000" \
    --entrypoint python agent - "$1" < services/api/scripts/ladder_smoke.py
}
check before || { docker logs --tail 80 "$API"; exit 1; }
docker kill "$API" >/dev/null  # in the middle of a ladder
sleep 4
docker start "$API" >/dev/null
check after || { docker logs --tail 80 "$API"; exit 1; }
