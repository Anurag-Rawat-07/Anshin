#!/usr/bin/env bash
# C-01: the ten test conversations, on a throwaway copy of the stack (make eval-conversations).
# A temporary api container with its own database (anshin_eval, migrated + seeded) and
# Redis db 1, its mocks pointing at itself and WhatsApp in simulator mode, so the demo
# database is never touched and no message goes to a real phone. Needs the stack up.
# The follow-up clock is off: it runs every minute and can move a journey during a case.
#   bash evals/run_conversations.sh                       # all cases, writes evals/results/
#   CASES="06 07" bash evals/run_conversations.sh         # some cases, prints only
#   COMPOSE_FILE=docker-compose.prod.yml EVAL_SERVER=AWS bash evals/run_conversations.sh
set -euo pipefail
cd "$(dirname "$0")/.."
export MSYS_NO_PATHCONV=1 # Git Bash on Windows: pass the container paths unchanged
export COMPOSE_FILE="${COMPOSE_FILE:-docker-compose.yml}"
HOST_DIR="$(pwd -W 2>/dev/null || pwd)" # D:/... on Git Bash, /opt/... on Linux
DB=anshin_eval
PSQL=(docker compose exec -T postgres psql -U anshin -v ON_ERROR_STOP=1)
drop_db() { "${PSQL[@]}" -d anshin -qc "DROP DATABASE IF EXISTS $DB WITH (FORCE)" >/dev/null 2>&1 || true; }
trap drop_db EXIT

drop_db
"${PSQL[@]}" -d anshin -qc "CREATE DATABASE $DB"

SELF=http://localhost:8000
docker compose run --rm --no-deps -T \
  -v "$HOST_DIR/evals:/evals" -v "$HOST_DIR/call-lab/src:/lab/src:ro" -e "LAB_SRC=/lab/src" \
  -e "DATABASE_URL=postgresql+asyncpg://anshin:anshin@postgres:5432/$DB" \
  -e "REDIS_URL=redis://redis:6379/1" \
  -e "FHIR_BASE_URL=$SELF/mock/fhir" -e "ABHA_BASE_URL=$SELF/mock/abha" \
  -e "QUEUE_BASE_URL=$SELF/mock/queue" -e "SMS_BASE_URL=$SELF/mock/sms" \
  -e "BILLING_BASE_URL=$SELF/mock/billing" -e "PAGING_BASE_URL=$SELF/mock/paging" \
  -e "WHATSAPP_TOKEN=" -e "WHATSAPP_PHONE_NUMBER_ID=" \
  -e "JOURNEY_SCHEDULER_ENABLED=false" \
  -e "API_URL=$SELF" -e "API_LOG=/tmp/api.log" -e "EVALS_DIR=/evals" -e "CASES=${CASES:-}" -e "TURN_GAP_S=${TURN_GAP_S:-2}" \
  -e "EVAL_SERVER=${EVAL_SERVER:-laptop}" -e "GIT_SHA=$(git rev-parse --short HEAD 2>/dev/null || echo unknown)" \
  -e "HOST_UID=$(id -u)" -e "HOST_GID=$(id -g)" \
  --entrypoint sh api -c '
    set -e
    alembic upgrade head >/dev/null 2>&1
    python -m app.db.seed >/dev/null
    python -c "import redis, os; redis.Redis.from_url(os.environ[\"REDIS_URL\"]).flushdb()"
    uvicorn app.main:app --host 127.0.0.1 --port 8000 --log-level warning >/tmp/api.log 2>&1 &
    for i in $(seq 1 60); do
      python -c "import httpx; httpx.get(\"http://localhost:8000/health\").raise_for_status()" 2>/dev/null && break
      sleep 1
    done
    status=0
    PYTHONPATH=/app python /evals/run_conversations.py || { status=$?; echo "--- api log (last 40 lines)"; tail -n 40 /tmp/api.log; }
    if grep -q "LLM attempt" /tmp/api.log; then
      echo "--- LLM errors in the api log (last 5)"; grep "LLM attempt" /tmp/api.log | tail -n 5
    fi
    chown "$HOST_UID:$HOST_GID" /evals/results/conversations-*.md 2>/dev/null || true
    exit $status
  '
