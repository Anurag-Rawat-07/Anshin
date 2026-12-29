#!/usr/bin/env bash
# The 16 calls with sound (lab.sh audio): a synthetic caller talks to the real voice agent in a
# LiveKit room, in eight places. Needs SARVAM_API_KEY, an LLM key and about 2 GB of free memory.
# Each call is saved at once; a second run makes only the missing ones.
#   bash call-lab/lab.sh audio                      # all; or: audio au-booking, audio au-booking-traffic
#   LAB_MODEL=gemini-3.1-flash-lite bash call-lab/lab.sh audio
set -euo pipefail
cd "$(dirname "$0")"
export MSYS_NO_PATHCONV=1
LAB=(docker compose -f docker-compose.yml --profile audio)
TRIES=3

"${LAB[@]}" up -d --wait lab # it knows the version and the model
read -r RUN LAB_MODEL < <("${LAB[@]}" exec -T -e "WANT=${LAB_MODEL:-}" lab python -c '
import os, httpx
p = {"model": os.environ["WANT"]} if os.environ["WANT"] else {}
b = httpx.get("http://127.0.0.1:4000/api/board", params=p, timeout=60).json()
print(b["run"], b["model"])' | tr -d '\r')
export LAB_MODEL
FOLDER="/lab/runs/$RUN/audio"
mkdir -p "runs/$RUN/audio"
trap '"${LAB[@]}" rm -sf engine livekit agent caller >/dev/null 2>&1' EXIT
"${LAB[@]}" up --build -d --wait engine
world() { "${LAB[@]}" exec -T engine python src/world.py "$@"; }
mapfile -t TODO < <(world todo "$FOLDER" "$@" | tr -d '\r')
echo "${#TODO[@]} calls with sound to make ($RUN)."
[ "${#TODO[@]}" -gt 0 ] || exit 0

"${LAB[@]}" up --build -d livekit agent caller
agent_log() { "${LAB[@]}" logs --no-log-prefix "$@" agent 2>&1; }
for _ in $(seq 1 120); do agent_log | grep -q "registered worker" && break; sleep 1; done
agent_log | grep -q "registered worker" || { echo "The voice agent did not start:"; agent_log --tail 40; exit 1; }
sleep 15 # LiveKit gives no call to an agent that is still busy with its own start

for id in "${TODO[@]}"; do
  for try in $(seq 1 "$TRIES"); do
    echo; echo "== $id"
    since="$(date -u +%Y-%m-%dT%H:%M:%SZ)"
    world prepare "$FOLDER" "$id"
    "${LAB[@]}" exec -T caller python /lab/src/audio.py "$id" "$FOLDER" 2>&1 | grep -v "Warning\|jws.encode" || true
    log="$(agent_log --since "$since")"
    grep -v '^{' <<<"$log" >"runs/$RUN/audio/$id.log" || true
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
    world after "$FOLDER" "$id"
    break
  done
  sleep "${CALL_GAP_S:-10}" # keeps the calls under 15 LLM requests a minute
done
"${LAB[@]}" exec -T -e "LAB_RUN=$RUN" lab python src/run.py grade
echo; echo "The calls with sound are on http://localhost:4000"
