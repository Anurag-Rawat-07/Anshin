#!/usr/bin/env bash
# Real WhatsApp messages (B-04, B-05) end to end, against a fake Meta. A throwaway api with
# its own database (anshin_wa) and Redis db 2: nothing leaves this computer, and the demo
# database is never touched. No LLM key is used (the demo script answers). Needs the stack up.
#   bash services/api/scripts/whatsapp_smoke.sh
set -euo pipefail

DB=anshin_wa
PSQL=(docker compose exec -T postgres psql -U anshin -v ON_ERROR_STOP=1)
drop_db() { "${PSQL[@]}" -d anshin -qc "DROP DATABASE IF EXISTS $DB WITH (FORCE)" >/dev/null 2>&1 || true; }
trap drop_db EXIT

drop_db
"${PSQL[@]}" -d anshin -qc "CREATE DATABASE $DB"

SELF=http://localhost:8000
docker compose run --rm --no-deps -T \
  -e "DATABASE_URL=postgresql+asyncpg://anshin:anshin@postgres:5432/$DB" \
  -e "REDIS_URL=redis://redis:6379/2" \
  -e "FHIR_BASE_URL=$SELF/mock/fhir" -e "ABHA_BASE_URL=$SELF/mock/abha" \
  -e "QUEUE_BASE_URL=$SELF/mock/queue" -e "SMS_BASE_URL=$SELF/mock/sms" \
  -e "BILLING_BASE_URL=$SELF/mock/billing" -e "PAGING_BASE_URL=$SELF/mock/paging" -e "JOURNEY_SCHEDULER_ENABLED=false" \
  -e "GEMINI_API_KEY=" -e "OPENAI_COMPATIBLE_API_KEY=" -e "DEMO_SCRIPT=true" \
  -e "WHATSAPP_GRAPH_URL=http://localhost:9000" -e "WHATSAPP_TOKEN=fake-token" \
  -e "WHATSAPP_PHONE_NUMBER_ID=1" -e "WHATSAPP_APP_SECRET=fake-secret" \
  -e "WHATSAPP_VERIFY_TOKEN=fake-verify" -e "WHATSAPP_CONNECTOR_ENABLED=false" \
  -e "WHATSAPP_BOOKING_TEMPLATE=anshin_booking_confirmation" \
  -e "DEMO_PHONE_MAP=pat_lakshmi=919800000002" \
  --entrypoint sh api -c "
    set -e
    alembic upgrade head >/dev/null 2>&1
    python -m app.db.seed >/dev/null
    python -m app.db.seed >/dev/null   # the phone map must survive a restart
    python -c \"import redis; redis.Redis(host='redis', db=2).flushdb()\"
    uvicorn app.main:app --host 127.0.0.1 --port 8000 > /tmp/api.log 2>&1 &
    for i in \$(seq 1 30); do python -c \"import httpx; httpx.get('$SELF/health')\" 2>/dev/null && break; sleep 1; done
    PYTHONPATH=/app python scripts/whatsapp_smoke.py || { tail -n 40 /tmp/api.log; exit 1; }
  "
