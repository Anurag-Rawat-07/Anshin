# Shared by run.sh and run_audio.sh (sourced, from the repo root).
export MSYS_NO_PATHCONV=1
export COMPOSE_FILE="${COMPOSE_FILE:-docker-compose.yml}"
ROOT="$(pwd -W 2>/dev/null || pwd)"
DB=anshin_lab
LAB_REDIS=anshin-lab-redis
SITE=/usr/local/lib/python3.11/site-packages
PSQL=(docker compose exec -T postgres psql -U anshin -v ON_ERROR_STOP=1)

# The version of the engine names the run: only calls of the same version are one result.
PARTS=(packages/anshin_core/anshin_core services/api/app services/agent/agent services/safety data)
ENGINE_SHA="$(git log -1 --format=%h -- "${PARTS[@]}")"
CHANGED="$(git status --porcelain -- "${PARTS[@]}"; git diff HEAD -- "${PARTS[@]}")"
[ -z "$CHANGED" ] || ENGINE_SHA="$ENGINE_SHA-changed-$(printf %s "$CHANGED" | git hash-object --stdin | cut -c1-6)"
# Another model than the one in .env (LLM_MODEL=... make call-lab) is a run of its own.
[ -z "${LLM_MODEL:-}" ] || ENGINE_SHA="$ENGINE_SHA-$LLM_MODEL"
RUN_DIR="/evals/call_lab/runs/$ENGINE_SHA"
mkdir -p "evals/call_lab/runs/$ENGINE_SHA/audio"

drop_db() {
  "${PSQL[@]}" -d anshin -qc "DROP DATABASE IF EXISTS $DB WITH (FORCE)" >/dev/null 2>&1 || true
}

# The source files of this folder, not the ones in the image.
CORE=(-v "$ROOT/packages/anshin_core/anshin_core:$SITE/anshin_core:ro" -v "$ROOT/evals:/evals")
SELF=http://localhost:8000
# No WhatsApp token and no real phone: nothing can leave this computer.
API_ARGS=(
  "${CORE[@]}"
  -v "$ROOT/services/api/app:/app/app:ro"
  -v "$ROOT/services/agent/agent:/opt/voice/agent:ro"
  -e "DATABASE_URL=postgresql+asyncpg://anshin:anshin@postgres:5432/$DB"
  -e "REDIS_URL=redis://$LAB_REDIS:6379/0"
  -e "FHIR_BASE_URL=$SELF/mock/fhir" -e "ABHA_BASE_URL=$SELF/mock/abha"
  -e "QUEUE_BASE_URL=$SELF/mock/queue" -e "SMS_BASE_URL=$SELF/mock/sms"
  -e "BILLING_BASE_URL=$SELF/mock/billing" -e "PAGING_BASE_URL=$SELF/mock/paging"
  -e "WHATSAPP_TOKEN=" -e "WHATSAPP_PHONE_NUMBER_ID=" -e "WHATSAPP_CONNECTOR_ENABLED=false"
  -e "DEMO_PHONE_MAP=" -e "JOURNEY_SCHEDULER_ENABLED=false"
  -e "API_URL=$SELF" -e "EVALS_DIR=/evals" -e "RUN_DIR=$RUN_DIR" -e "ENGINE_SHA=$ENGINE_SHA"
  -e "GIT_SHA=$(git rev-parse --short HEAD)" -e "EVAL_SERVER=${EVAL_SERVER:-laptop}"
  -e "CASES=" -e "LAB_CASES=${CASES:-}" -e "AGAIN=${AGAIN:-}"
)
[ -z "${LLM_MODEL:-}" ] || API_ARGS+=(-e "LLM_MODEL=$LLM_MODEL")
