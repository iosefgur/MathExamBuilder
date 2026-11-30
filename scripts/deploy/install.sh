#!/usr/bin/env bash
# MathExamBuilder installer (Linux / macOS, Docker with Compose v2).
#   ./install.sh [--web-port 8790] [--db-port 55432] [--project mathexam] [--replace-data]
# Re-running is safe: an existing database is kept unless --replace-data is given.
set -euo pipefail
PKG="$(cd "$(dirname "$0")" && pwd)"
APP="$PKG/app"
WEB_PORT=8790; DB_PORT=55432; PROJECT=mathexam; REPLACE=0
while [ $# -gt 0 ]; do
  case "$1" in
    --web-port) WEB_PORT="$2"; shift 2;;
    --db-port) DB_PORT="$2"; shift 2;;
    --project) PROJECT="$2"; shift 2;;
    --replace-data) REPLACE=1; shift;;
    *) echo "unknown option $1"; exit 1;;
  esac
done
step() { printf '\n== %s\n' "$1"; }
fail() { echo "ERROR: $1" >&2; exit 1; }
dc() { docker compose --project-directory "$APP" "$@"; }
wait_healthy() {
  for _ in $(seq 1 "$2"); do [ "$(dc ps "$1" --format '{{.Health}}' 2>/dev/null)" = healthy ] && return 0; sleep 2; done
  fail "$1 did not become healthy"
}

step "Checking Docker"
command -v docker >/dev/null || fail "Docker isn't installed"
docker version >/dev/null 2>&1 || fail "Docker isn't running"
docker compose version >/dev/null 2>&1 || fail "Docker Compose v2 is missing"
APP_IMAGE=$(grep -o '"app_image": *"[^"]*"' "$PKG/MANIFEST.json" | sed 's/.*"\([^"]*\)"$/\1/')

step "Writing settings (app/.env)"
sed -i.bak -e "s|^COMPOSE_PROJECT_NAME=.*|COMPOSE_PROJECT_NAME=$PROJECT|" -e "s|^HOST_PROJECT_DIR=.*|HOST_PROJECT_DIR=|" \
  -e "s|^POSTGRES_HOST_PORT=.*|POSTGRES_HOST_PORT=$DB_PORT|" -e "s|^WEB_HOST_PORT=.*|WEB_HOST_PORT=$WEB_PORT|" "$APP/.env"
rm -f "$APP/.env.bak"
mkdir -p "$APP/data/nas_offline" "$APP/data/exports" "$APP/library" "$APP/.secrets"

OFFLINE=0
if [ -f "$PKG/images/app.tar" ]; then
  OFFLINE=1
  step "Loading Docker images (offline package)"
  for t in app postgres ollama; do docker load -i "$PKG/images/$t.tar" >/dev/null; done
  docker tag "$APP_IMAGE" "$PROJECT-mcp:latest"; docker tag "$APP_IMAGE" "$PROJECT-web:latest"
else
  step "Building the app image (needs internet)"
  dc build mcp web
fi

step "Database"
dc up -d db; wait_healthy db 60
HAS=$(dc exec -T db psql -U mathadmin -d math_exams -At -c "SELECT to_regclass('public.exercises') IS NOT NULL")
if [ "$HAS" = t ] && [ "$REPLACE" = 0 ]; then
  echo "Existing database kept. Use --replace-data to load the package snapshot."
else
  dc stop mcp web >/dev/null 2>&1 || true
  dc cp "$PKG/db/mathexam.dump" db:/tmp/mathexam.dump
  dc exec -T db pg_restore -U mathadmin -d math_exams --clean --if-exists --no-owner /tmp/mathexam.dump || echo "pg_restore warnings (usually harmless)"
  dc exec -T db rm -f /tmp/mathexam.dump
fi
echo "exercises: $(dc exec -T db psql -U mathadmin -d math_exams -At -c 'SELECT count(*) FROM exercises')"

step "Embedding model (bge-m3)"
dc up -d ollama; wait_healthy ollama 90
if ! dc exec -T ollama ollama list | grep -q bge-m3; then
  if [ -f "$PKG/images/ollama-bge-m3.tar" ]; then
    dc cp "$PKG/images/ollama-bge-m3.tar" ollama:/tmp/bge.tar
    dc exec -T ollama sh -c "mkdir -p /root/.ollama/models && tar xf /tmp/bge.tar -C /root/.ollama/models && rm /tmp/bge.tar"
  else
    dc exec -T ollama ollama pull bge-m3
  fi
fi

step "Starting the app"
if [ "$OFFLINE" = 1 ]; then dc up -d --no-build; else dc up -d; fi
URL="http://localhost:$WEB_PORT"
for _ in $(seq 1 60); do curl -fs "$URL/api/meta" >/dev/null && break; sleep 2; done
curl -fs "$URL/api/meta" >/dev/null || fail "the web app didn't answer at $URL"
echo
echo "✓ MathExamBuilder is running: $URL"
echo "  Stop: docker compose --project-directory \"$APP\" stop · Uninstall: ... down -v"
