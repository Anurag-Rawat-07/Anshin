#!/usr/bin/env bash
# The clinic setup page: a clinic uploads its own doctors, and Anshin books only with them.
# A throwaway database (anshin_clinic) and Redis db 8: the demo database is never touched, and
# nothing leaves this computer. No LLM key is used. Needs the stack up.
#   bash services/api/scripts/clinic_smoke.sh
set -euo pipefail

DB=anshin_clinic
PSQL=(docker compose exec -T postgres psql -U anshin -v ON_ERROR_STOP=1)
drop_db() { "${PSQL[@]}" -d anshin -qc "DROP DATABASE IF EXISTS $DB WITH (FORCE)" >/dev/null 2>&1 || true; }
trap drop_db EXIT

drop_db
"${PSQL[@]}" -d anshin -qc "CREATE DATABASE $DB"

SELF=http://localhost:8000
docker compose run --rm --no-deps -T \
  -e "DATABASE_URL=postgresql+asyncpg://anshin:anshin@postgres:5432/$DB" \
  -e "REDIS_URL=redis://redis:6379/8" -e "FHIR_BASE_URL=$SELF/mock/fhir" \
  -e "WHATSAPP_TOKEN=" -e "WHATSAPP_PHONE_NUMBER_ID=" -e "DEMO_PHONE_MAP=" \
  -e "GEMINI_API_KEY=" -e "OPENAI_COMPATIBLE_API_KEY=" -e "JOURNEY_SCHEDULER_ENABLED=false" \
  --entrypoint sh api -c "
    set -e
    alembic upgrade head >/dev/null 2>&1
    python -m app.db.seed >/dev/null 2>&1
    uvicorn app.main:app --host 127.0.0.1 --port 8000 > /tmp/api.log 2>&1 &
    for i in \$(seq 1 30); do python -c \"import httpx; httpx.get('$SELF/health')\" 2>/dev/null && break; sleep 1; done
    PYTHONPATH=/app python scripts/clinic_smoke.py || { tail -n 40 /tmp/api.log; exit 1; }
  "
