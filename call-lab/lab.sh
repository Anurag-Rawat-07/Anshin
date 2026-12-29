#!/usr/bin/env bash
# The call lab (README.md). Its own stack: Anshin's demo does not have to run.
#   bash call-lab/lab.sh up                    # start it: http://localhost:4000
#   bash call-lab/lab.sh run --batch 1         # the first ten calls, and wait for the result
#   bash call-lab/lab.sh run red-flag bk-03    # a category, or ids that start with this
#   bash call-lab/lab.sh run --model gemini-3.1-flash-lite --rpm 10
#   bash call-lab/lab.sh status | stop | logs | down
#   bash call-lab/lab.sh audio [au-booking]    # the 16 calls with sound (SARVAM_API_KEY)
#   bash call-lab/lab.sh grade <run>           # grade saved calls again, no call is made
#   bash call-lab/lab.sh test                  # the lab's own tests (no keys, no stack)
set -euo pipefail
cd "$(dirname "$0")"
export MSYS_NO_PATHCONV=1 # Git Bash on Windows: pass the container paths unchanged
LAB=(docker compose -f docker-compose.yml)
what="${1:-up}"
shift || true
case "$what" in
  up)
    "${LAB[@]}" up --build -d --wait lab
    echo "The call lab: http://localhost:4000"
    ;;
  down) "${LAB[@]}" --profile audio down ;;
  logs) "${LAB[@]}" logs -f lab ;;
  run | status | stop) "${LAB[@]}" exec -T lab python src/cli.py "$what" "$@" ;;
  grade) "${LAB[@]}" exec -T -e "LAB_RUN=$1" lab python src/run.py grade ;;
  audio) bash audio.sh "$@" ;;
  test)
    docker run --rm -v "$(pwd -W 2>/dev/null || pwd):/lab:ro" -w /lab python:3.11-slim sh -c \
      "pip install -q --root-user-action=ignore pytest pytest-asyncio pyyaml numpy tzdata \
       && python -m pytest -q -p no:cacheprovider -o asyncio_mode=auto tests"
    ;;
  *)
    sed -n '2,12p' lab.sh
    exit 1
    ;;
esac
