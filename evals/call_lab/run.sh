#!/usr/bin/env bash
# C-09, the call lab (make call-lab). Text calls in a throwaway api with its own database
# (anshin_lab) and its own Redis, so nothing shows on the dashboard, nothing lands in the demo
# database and no message goes to a real phone. It tests the source files of this folder, not
# the image that is running. Needs the stack up.
#   bash evals/call_lab/run.sh                      # all 60; goes on where the last run stopped
#   BATCH=1/4 bash evals/call_lab/run.sh            # the first 15
#   CASES="red-flag bk-03" bash evals/call_lab/run.sh
#   MAX_REQUESTS=150 bash evals/call_lab/run.sh     # stop after about 150 LLM requests
#   AGAIN=1 CASES=bk-03 bash evals/call_lab/run.sh  # make a saved call again
#   REPORT=1 bash evals/call_lab/run.sh             # no calls: grade the saved ones again
#   LLM_MODEL=gemini-3.1-flash-lite bash evals/call_lab/run.sh   # with another model
#   AUDIO=1 bash evals/call_lab/run.sh              # the 16 calls with sound (run_audio.sh)
#   TEST=1 bash evals/call_lab/run.sh               # the lab's own tests (no keys, no stack)
set -euo pipefail
cd "$(dirname "$0")/../.."
if [ -n "${TEST:-}" ]; then
  MSYS_NO_PATHCONV=1 exec docker run --rm -v "$(pwd -W 2>/dev/null || pwd)/evals:/evals:ro" -w /evals/call_lab \
    python:3.11-slim sh -c "pip install -q --root-user-action=ignore pytest pytest-asyncio pyyaml numpy \
      && python -m pytest -q -p no:cacheprovider -o asyncio_mode=auto"
fi
[ -z "${AUDIO:-}" ] || bash evals/call_lab/run_audio.sh
[ -z "${AUDIO:-}" ] || REPORT=1
source evals/call_lab/common.sh

clean() {
  docker rm -f "$LAB_REDIS" >/dev/null 2>&1 || true
  drop_db
}
trap clean EXIT
clean
"${PSQL[@]}" -d anshin -qc "CREATE DATABASE $DB"
docker compose run -d --no-deps --name "$LAB_REDIS" redis >/dev/null

docker compose run --rm --no-deps -T "${API_ARGS[@]}" \
  -e "API_LOG=/tmp/api.log" -e "BATCH=${BATCH:-}" -e "LLM_RPM=${LLM_RPM:-15}" \
  -e "MAX_REQUESTS=${MAX_REQUESTS:-0}" -e "TURN_GAP_S=${TURN_GAP_S:-1}" \
  -e "REPORT=${REPORT:-}" -e "JUDGE=${JUDGE:-1}" \
  -e "HOST_UID=$(id -u)" -e "HOST_GID=$(id -g)" \
  --entrypoint sh api -c '
    set -e
    touch /tmp/api.log
    if [ -z "$REPORT" ]; then
      alembic upgrade head >/dev/null 2>&1
      python -m app.db.seed >/dev/null
      uvicorn app.main:app --host 127.0.0.1 --port 8000 --log-level warning >/tmp/api.log 2>&1 &
      for i in $(seq 1 90); do
        python -c "import httpx; httpx.get(\"http://localhost:8000/health\").raise_for_status()" 2>/dev/null && break
        sleep 1
      done
    fi
    export PYTHONPATH=/app:/opt/voice
    status=0
    [ -n "$REPORT" ] || python /evals/call_lab/lab.py || status=$?
    [ $status -eq 0 ] || { echo "--- api log (last 40 lines)"; tail -n 40 /tmp/api.log; }
    python /evals/call_lab/report.py || status=$?
    chown -R "$HOST_UID:$HOST_GID" /evals/call_lab/runs /evals/results 2>/dev/null || true
    exit $status
  '
