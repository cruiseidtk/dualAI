#!/usr/bin/env bash
set -euo pipefail

ROOT="$(cd "$(dirname "$0")/.." && pwd)"
cd "$ROOT"

DEFAULT_PORT="12000"

read_env_port() {
  [ -f .env ] || return 0
  sed -n -E 's/^[[:space:]]*PORT[[:space:]]*=[[:space:]]*"?([^"# ]+)"?.*/\1/p' .env | head -n 1
}

PORT="${PORT:-$(read_env_port)}"
PORT="${PORT:-$DEFAULT_PORT}"
LOG="var/run-prod.log"
PID="var/run-prod.pid"
DEV_PID="var/run-dev.pid"
CONTROL_PORT_FILE="var/dualai-control.port"
URL="http://localhost:${PORT}/docs"

usage() {
  cat <<EOF
Usage: ./scripts/run-prod.sh [start|stop|status|logs|build|pull|help]

Starts dualAI in production mode. If docker-compose.yml exists, Docker
Compose is used. Otherwise this repo falls back to local uvicorn without
reload because no Dockerfile/docker-compose.yml is present.
With no argument, this script defaults to start.

Commands:
  start   Start production mode.
  stop    Stop production mode.
  status  Show Docker Compose status or local pid status.
  logs    Tail Docker Compose logs or var/run-prod.log.
  build   Build Docker Compose services when docker-compose.yml exists.
  pull    Pull Docker Compose service images when docker-compose.yml exists.
  help    Show this help.

Environment:
  PORT    Port to listen on. Defaults to .env PORT, then ${DEFAULT_PORT}.

Files:
  Log:    var/run-prod.log
  PID:    var/run-prod.pid

Examples:
  ./scripts/run-prod.sh start
  PORT=15000 ./scripts/run-prod.sh start
EOF
}

mkdir -p var

has_compose_file() {
  [ -f docker-compose.yml ] || [ -f docker-compose.yaml ] || [ -f compose.yml ] || [ -f compose.yaml ]
}

is_running() {
  local pidfile="$1"
  [ -f "$pidfile" ] && kill -0 "$(cat "$pidfile")" 2>/dev/null
}

stop_pid() {
  local pidfile="$1"
  local label="$2"
  if ! is_running "$pidfile"; then
    rm -f "$pidfile"
    return 0
  fi
  local pid
  pid="$(cat "$pidfile")"
  echo "stopping ${label} pid ${pid}"
  kill "$pid" 2>/dev/null || true
  for _ in $(seq 1 20); do
    if ! kill -0 "$pid" 2>/dev/null; then
      rm -f "$pidfile"
      return 0
    fi
    sleep 0.2
  done
  kill -9 "$pid" 2>/dev/null || true
  rm -f "$pidfile"
}

listener_pids() {
  if command -v lsof >/dev/null 2>&1; then
    lsof -tiTCP:"$PORT" -sTCP:LISTEN 2>/dev/null || true
  fi
}

stop_dev_control_port() {
  local pid
  for pid in $(listener_pids); do
    local command
    command="$(ps -p "$pid" -o command= 2>/dev/null || true)"
    case "$command" in
      *dualai.cli*executor*|*dualai\ executor*)
        echo "stopping dualai executor pid ${pid} on port ${PORT}"
        kill "$pid" 2>/dev/null || true
        ;;
    esac
  done
  rm -f "$CONTROL_PORT_FILE"
}

ensure_env() {
  if [ ! -f .env ] && [ -f .env.example ]; then
    cp .env.example .env
  fi
  if [ ! -f .env ]; then
    : >.env
  fi
  if grep -qE '^[[:space:]]*PORT[[:space:]]*=' .env; then
    local tmp=".env.tmp.$$"
    awk -v port="$PORT" '
      BEGIN { done = 0 }
      /^[[:space:]]*PORT[[:space:]]*=/ {
        if (!done) {
          print "PORT=" port
          done = 1
        }
        next
      }
      { print }
      END {
        if (!done) {
          print "PORT=" port
        }
      }
    ' .env >"$tmp"
    mv "$tmp" .env
  else
    printf '\nPORT=%s\n' "$PORT" >>.env
  fi
}

ensure_python_env() {
  if [ -x .venv/bin/uvicorn ]; then
    return 0
  fi
  if command -v uv >/dev/null 2>&1; then
    uv venv
    uv pip install -e "."
    return 0
  fi
  if ! command -v python3 >/dev/null 2>&1; then
    echo "python3 is required to create .venv" >&2
    return 1
  fi
  python3 -m venv .venv
  .venv/bin/python -m pip install -U pip
  .venv/bin/python -m pip install -e "."
}

http_ok() {
  if command -v curl >/dev/null 2>&1; then
    curl -fsS "$URL" >/dev/null 2>&1
    return $?
  fi
  .venv/bin/python - "$URL" <<'PY' >/dev/null 2>&1
import sys
from urllib.request import urlopen

with urlopen(sys.argv[1], timeout=2) as response:
    raise SystemExit(0 if response.status < 500 else 1)
PY
}

wait_until_ready() {
  for _ in $(seq 1 60); do
    if http_ok; then
      return 0
    fi
    sleep 0.5
  done
  echo "prod server did not become healthy; see ${LOG}" >&2
  return 1
}

compose() {
  docker compose "$@"
}

start_local() {
  if is_running "$PID"; then
    if wait_until_ready; then
      echo "$URL"
      return 0
    fi
    echo "stale prod process detected; stopping it" >&2
    stop_pid "$PID" "prod"
  fi
  stop_pid "$DEV_PID" "dev"
  stop_dev_control_port
  ensure_env
  ensure_python_env
  : >"$LOG"
  .venv/bin/python -m uvicorn dualai.app_factory:production_app \
    --factory --host 0.0.0.0 --port "$PORT" >>"$LOG" 2>&1 &
  echo "$!" >"$PID"
  if wait_until_ready; then
    echo "$URL"
    return 0
  fi
  stop_pid "$PID" "prod"
  return 1
}

start() {
  stop_pid "$DEV_PID" "dev"
  stop_dev_control_port
  ensure_env
  if has_compose_file; then
    PORT="$PORT" compose up -d --build
    wait_until_ready
    echo "$URL"
    return 0
  fi
  start_local
}

stop() {
  if has_compose_file; then
    compose down
  fi
  stop_pid "$PID" "prod"
}

status() {
  if has_compose_file; then
    compose ps
    return 0
  fi
  if is_running "$PID"; then
    echo "prod running pid $(cat "$PID") on port ${PORT}"
    return 0
  fi
  echo "prod stopped"
  return 1
}

case "${1:-start}" in
  start) start ;;
  stop) stop ;;
  status) status ;;
  logs)
    if has_compose_file; then compose logs -f; else touch "$LOG"; tail -f "$LOG"; fi
    ;;
  build)
    if has_compose_file; then compose build; else echo "no docker-compose.yml found; local prod has nothing to build"; fi
    ;;
  pull)
    if has_compose_file; then compose pull; else echo "no docker-compose.yml found; local prod has nothing to pull"; fi
    ;;
  help|-h|--help) usage ;;
  *) usage >&2; exit 2 ;;
esac
