#!/usr/bin/env bash
# Scripted test calls (task A-04), from the repo root with the stack up and the keys set:
#   bash services/agent/eval/campaign/run_calls.sh            # all calls
#   bash services/agent/eval/campaign/run_calls.sh 1 4 x2     # some of them
# On the server: COMPOSE_FILE=docker-compose.prod.yml bash services/agent/eval/campaign/run_calls.sh
# Uses a little Sarvam credit and Gemini quota. Prints the report; every run keeps its details in
# its own folder, eval/campaign/out/<time>/ (not in git).
set -euo pipefail
cd "$(dirname "$0")/../../../.."
export MSYS_NO_PATHCONV=1
ROOT=$(pwd -W 2>/dev/null || pwd)
DIR=services/agent/eval/campaign
OUT=${OUT:-$ROOT/$DIR/out/$(date +%Y%m%d-%H%M%S)}   # a new folder per run
IDS=("$@")
[ ${#IDS[@]} -gt 0 ] || IDS=(1 2 3 4 5 6 7 8 9 10 x1 x2 x3)

reset() { docker compose exec -T api python - "$@" <"$DIR/reset.py"; }
agent() {
  docker compose run --rm --no-deps -T -v "$ROOT/services/agent/eval:/app/eval:ro" \
    -v "$ROOT/services/agent/scripts:/app/scripts:ro" -v "$OUT:/out" "$@"
}
mkdir -p "$OUT"
reset save
trap 'reset restore' EXIT
for id in "${IDS[@]}"; do
  for what in fresh visit; do
    who=$(agent --entrypoint python agent eval/campaign/check_calls.py --setup $what "$id" 2>/dev/null)
    # shellcheck disable=SC2086
    [ -z "$who" ] || reset $what $who
  done
  agent -e CASE="$id" --entrypoint python agent eval/campaign/run_call.py || true
done
agent --entrypoint python agent eval/campaign/check_calls.py --scripted "${IDS[@]}" \
  >"$OUT/report.md"
cat "$OUT/report.md"
