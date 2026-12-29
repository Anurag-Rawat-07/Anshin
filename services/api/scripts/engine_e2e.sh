#!/usr/bin/env bash
# Live engine check (A1.2 tools, A1.3 conversation, A1.4 language) on a throwaway copy:
# a temporary api container with its own database (anshin_e2e, migrated + seeded) and
# Redis db 1, its mocks pointing at itself. The demo database is never touched.
# Needs the stack up (make up). The conversation needs the LLM key in .env.
#   bash services/api/scripts/engine_e2e.sh [kn|hi|en] [all|tools|chat|unknown]
set -euo pipefail

LANG_ARG="${1:-kn}"
PHASE="${2:-all}"
DB=anshin_e2e
PSQL=(docker compose exec -T postgres psql -U anshin -v ON_ERROR_STOP=1)
drop_db() { "${PSQL[@]}" -d anshin -qc "DROP DATABASE IF EXISTS $DB WITH (FORCE)" >/dev/null 2>&1 || true; }
trap drop_db EXIT

drop_db
"${PSQL[@]}" -d anshin -qc "CREATE DATABASE $DB"

SELF=http://localhost:8000
docker compose run --rm --no-deps -T \
  -e "DATABASE_URL=postgresql+asyncpg://anshin:anshin@postgres:5432/$DB" \
  -e "REDIS_URL=redis://redis:6379/1" \
  -e "FHIR_BASE_URL=$SELF/mock/fhir" -e "ABHA_BASE_URL=$SELF/mock/abha" \
  -e "QUEUE_BASE_URL=$SELF/mock/queue" -e "SMS_BASE_URL=$SELF/mock/sms" \
  -e "BILLING_BASE_URL=$SELF/mock/billing" -e "PAGING_BASE_URL=$SELF/mock/paging" \
  -e "WHATSAPP_TOKEN=" -e "WHATSAPP_PHONE_NUMBER_ID=" \
  --entrypoint sh api -c "
    set -e
    alembic upgrade head >/dev/null 2>&1
    python -m app.db.seed >/dev/null
    # the seeded demo journey for Lakshmi is ESCALATED (bookings paused): retire it so
    # the conversation starts a fresh journey, as a new booking would
    python -c \"
import asyncio
from sqlalchemy import update
from app.db.models import Journey
from app.db.session import SessionLocal
async def main():
    async with SessionLocal() as s:
        await s.execute(update(Journey).where(Journey.id == 'jrn_lakshmi').values(is_active=False))
        await s.commit()
asyncio.run(main())
\"
    redis-cli -h redis -n 1 flushdb >/dev/null 2>&1 || python -c \"import redis; redis.Redis(host='redis', db=1).flushdb()\"
    uvicorn app.main:app --host 127.0.0.1 --port 8000 --log-level warning &
    for i in \$(seq 1 30); do python -c \"import httpx; httpx.get('$SELF/health')\" 2>/dev/null && break; sleep 1; done
    PYTHONPATH=/app python scripts/engine_e2e.py $LANG_ARG $PHASE
  "
