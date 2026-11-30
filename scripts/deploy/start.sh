#!/usr/bin/env bash
# MathExamBuilder launcher (Linux / macOS):  ./start.sh  |  ./start.sh stop  |  ./start.sh status
set -uo pipefail
PKG="$(cd "$(dirname "$0")" && pwd)"
APP="$PKG/app"
PORT=$(sed -n 's/^WEB_HOST_PORT=\([0-9]*\).*/\1/p' "$APP/.env" | head -1); PORT=${PORT:-8790}
URL="http://localhost:$PORT"
dc() { docker compose --project-directory "$APP" "$@"; }
alive() { curl -fs --max-time 3 "http://127.0.0.1:$PORT/api/meta" >/dev/null; }

docker version >/dev/null 2>&1 || {
  if [ "$(uname)" = Darwin ] && [ "${1:-}" != stop ]; then
    echo "Starting Docker Desktop..."; open -a Docker
    for _ in $(seq 1 60); do docker version >/dev/null 2>&1 && break; sleep 3; done
  fi
  docker version >/dev/null 2>&1 || { echo "Docker is not running. Start it and try again."; exit 1; }
}

case "${1:-start}" in
  stop) dc stop >/dev/null && echo "Stopped. Your data is kept."; exit 0;;
  status) dc ps; alive && echo "The app answers at $URL" || { echo "The app does not answer at $URL"; exit 1; }; exit 0;;
esac

if ! alive; then
  echo "Starting MathExamBuilder..."
  UP=$(dc up -d 2>&1)
  for _ in $(seq 1 90); do alive && break; sleep 2; printf .; done; echo
  if ! alive; then
    echo "MathExamBuilder did not answer at $URL."
    echo "---- docker compose up ----"; echo "$UP" | tail -5
    echo "---- containers ----"; dc ps -a
    echo "---- web log ----"; dc logs web --tail 40
    exit 1
  fi
fi
echo "MathExamBuilder is running: $URL"
if command -v open >/dev/null; then open "$URL"; elif command -v xdg-open >/dev/null; then xdg-open "$URL" >/dev/null 2>&1; fi
