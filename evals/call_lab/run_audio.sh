#!/usr/bin/env bash
# The call lab's 16 calls with sound (make call-lab AUDIO=1). A LiveKit server, a Redis, an api
# and a voice agent of its own, and a caller container for each call. Needs SARVAM_API_KEY, an
# LLM key, about 2 GB of free memory and the stack up. Each call is saved at once; a second run
# makes only the missing ones. CASES="au-booking" or one id picks some of them.
set -euo pipefail
cd "$(dirname "$0")/../.."
source evals/call_lab/common.sh
LIVEKIT=anshin-lab-livekit
API=anshin-lab-api
AGENT=anshin-lab-agent
AUDIO_DIR="$RUN_DIR/audio"
TRIES=3
VOICE=(docker compose -f "$COMPOSE_FILE" -f evals/call_lab/compose.yml)

clean() {
  docker rm -f "$AGENT" "$API" "$LIVEKIT" "$LAB_REDIS" >/dev/null 2>&1 || true
  drop_db
}
trap clean EXIT
clean
KEYS=(-e LIVEKIT_API_KEY=devkey -e LIVEKIT_API_SECRET=secret)
"${PSQL[@]}" -d anshin -qc "CREATE DATABASE $DB"
docker compose run -d --no-deps --name "$LAB_REDIS" redis >/dev/null
docker compose run -d --no-deps --name "$API" "${API_ARGS[@]}" "${KEYS[@]}" \
  -e "LIVEKIT_URL=ws://$LIVEKIT:7880" --entrypoint sh api -c '
    set -e
    alembic upgrade head >/dev/null 2>&1
    python -m app.db.seed >/dev/null
    export PYTHONPATH=/app
    exec uvicorn app.main:app --host 0.0.0.0 --port 8000
  ' >/dev/null
world() { docker exec -e PYTHONPATH=/app "$API" python /evals/call_lab/world.py "$@"; }
wait_for() { # what, seconds, command...
  local what="$1" limit="$2"; shift 2
  for _ in $(seq 1 "$limit"); do "$@" >/dev/null 2>&1 && return 0; sleep 1; done
  echo "$what did not start:"; return 1
}
wait_for "The api" 120 docker exec "$API" python -c \
  'import httpx; httpx.get("http://localhost:8000/health").raise_for_status()' \
  || { docker logs --tail 40 "$API"; exit 1; }
mapfile -t TODO < <(world todo "$AUDIO_DIR" | tr -d '\r')
echo "${#TODO[@]} audio calls to make."
[ "${#TODO[@]}" -gt 0 ] || exit 0

docker compose run -d --no-deps --name "$LIVEKIT" livekit >/dev/null
B="http://$API:8000"
AGENT_ARGS=(
  "${CORE[@]}" "${KEYS[@]}"
  -v "$ROOT/services/agent/agent:/app/agent:ro" -v "$ROOT/services/agent/eval:/app/eval:ro"
  -v "$ROOT/services/agent/scripts:/app/scripts:ro"
  -e "LIVEKIT_URL=ws://localhost:7880" -e "REDIS_URL=redis://$LAB_REDIS:6379/0"
  -e "API_INTERNAL_URL=$B" -e "FHIR_BASE_URL=$B/mock/fhir" -e "ABHA_BASE_URL=$B/mock/abha"
  -e "QUEUE_BASE_URL=$B/mock/queue" -e "SMS_BASE_URL=$B/mock/sms"
  -e "BILLING_BASE_URL=$B/mock/billing" -e "PAGING_BASE_URL=$B/mock/paging" -e "WHATSAPP_TOKEN="
)
[ -z "${LLM_MODEL:-}" ] || AGENT_ARGS+=(-e "LLM_MODEL=$LLM_MODEL")
"${VOICE[@]}" run -d --no-deps --name "$AGENT" "${AGENT_ARGS[@]}" agent >/dev/null
registered() { docker logs "$AGENT" 2>&1 | grep -q "registered worker"; }
wait_for "The voice agent" 120 registered || { docker logs --tail 40 "$AGENT"; exit 1; }
sleep 15 # LiveKit gives no call to an agent that is still busy with its own start

for id in "${TODO[@]}"; do
  for try in $(seq 1 "$TRIES"); do
    echo; echo "== $id"
    since="$(date -u +%Y-%m-%dT%H:%M:%SZ)"
    world prepare "$AUDIO_DIR" "$id"
    "${VOICE[@]}" run --rm --no-deps -T "${AGENT_ARGS[@]}" --entrypoint python agent \
      /evals/call_lab/audio.py "$id" "$AUDIO_DIR" 2>&1 | grep -v "Warning\|jws.encode" || true
    log="$(docker logs --since "$since" "$AGENT" 2>&1)"
    grep -v '^{' <<<"$log" >"evals/call_lab/runs/$ENGINE_SHA/audio/$id.log" || true
    if ! grep -q "joined room" <<<"$log"; then
      echo "  ! no agent took this call; the same call again (try $try of $TRIES)"
      sleep 10
      continue
    fi
    if grep -q "LLM attempt [0-9]* failed: .*429" <<<"$log"; then
      if grep -qi "PerDay\|per day" <<<"$log"; then
        echo "STOPPED: the LLM's daily limit is used up. Run the same command again tomorrow."
        exit 0
      fi
      echo "  ! the LLM's limit is reached; the same call again in 60 s (try $try of $TRIES)"
      sleep 60
      continue
    fi
    grep "LLM attempt [0-9]* failed" <<<"$log" | grep -v '^{' | cut -c1-160 || true # counts as it is
    world after "$AUDIO_DIR" "$id"
    break
  done
  sleep "${CALL_GAP_S:-10}" # keeps the calls under 15 LLM requests a minute
done
