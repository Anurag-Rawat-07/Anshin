#!/usr/bin/env bash
# Patient data is encrypted in the database, also what was there before PII_KEY, and ABHA plugs in.
# A throwaway database (anshin_pii) and Redis db 7: the demo database is never touched, and nothing
# leaves this computer. Needs the stack up.
#   bash services/api/scripts/pii_smoke.sh
set -euo pipefail

DB=anshin_pii
PSQL=(docker compose exec -T postgres psql -U anshin -v ON_ERROR_STOP=1)
drop_db() { "${PSQL[@]}" -d anshin -qc "DROP DATABASE IF EXISTS $DB WITH (FORCE)" >/dev/null 2>&1 || true; }
trap drop_db EXIT

drop_db
"${PSQL[@]}" -d anshin -qc "CREATE DATABASE $DB"

docker compose run --rm --no-deps -T \
  -e "DATABASE_URL=postgresql+asyncpg://anshin:anshin@postgres:5432/$DB" \
  -e "REDIS_URL=redis://redis:6379/7" -e "ABHA_BASE_URL=http://localhost:8000/mock/abha" \
  -e "WHATSAPP_TOKEN=" -e "WHATSAPP_PHONE_NUMBER_ID=" -e "DEMO_PHONE_MAP=" -e "PII_KEY=" \
  --entrypoint sh api -c "
    set -e
    alembic upgrade head >/dev/null 2>&1
    python -m app.db.seed >/dev/null          # as before: no key, plain text
    export PYTHONPATH=/app PII_KEY=a-key-only-for-this-smoke-test-0123456789
    python -m app.db.protect
    python -m app.db.seed >/dev/null          # the next start: nothing twice
    python -m app.db.protect
    python scripts/pii_smoke.py
  "
